"""Object store behind one small interface (T-121, NFR-006 / NFR-018).

Keys are `tenants/{tenant_id}/{domain}/...`; the two older layouts written before T-121 (`{tenant}/{kb}/{doc}` and
`skills/{tenant}/...`) stay readable. A key never contains user-supplied text. Signed download URLs are only issued for
a key that belongs to the asking tenant.
"""

import base64
import hashlib
import hmac
import logging
import re
import time
from pathlib import Path
from typing import Protocol
from urllib.parse import quote
from uuid import UUID

from zhideck.config import settings

logger = logging.getLogger(__name__)
_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_TENANT_PATTERNS = (
    re.compile(rf"^tenants/({_UUID})/"),
    re.compile(rf"^skills/({_UUID})/"),
    re.compile(rf"^({_UUID})/"),
)
_SAFE_PART = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class ObjectStoreError(RuntimeError):
    pass


class ObjectStore(Protocol):
    def save(self, key: str, data: bytes) -> None: ...
    def read(self, key: str) -> bytes: ...
    def exists(self, key: str) -> bool: ...
    def delete(self, key: str) -> None: ...
    def signed_url(self, key: str, expires_in: int, filename: str) -> str: ...


def tenant_key(tenant_id: UUID, domain: str, *parts: object) -> str:
    """The only way to build a key: tenant first, then a fixed domain name, then ids."""
    segments = [str(tenant_id), domain, *(str(part) for part in parts)]
    for segment in segments[1:]:
        if not _SAFE_PART.match(segment) or segment in (".", ".."):
            raise ValueError("unsafe object key segment")
    return "tenants/" + "/".join(segments)


def key_tenant(key: str) -> UUID | None:
    for pattern in _TENANT_PATTERNS:
        match = pattern.match(key)
        if match:
            return UUID(match.group(1))
    return None


def assert_tenant_key(key: str, tenant_id: UUID) -> None:
    if key_tenant(key) != tenant_id:
        raise PermissionError("object key belongs to another tenant")


class LocalStore:
    def __init__(self, root: str) -> None:
        self._root_dir = root

    def _root(self) -> Path:
        root = Path(self._root_dir).resolve()
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _path(self, key: str) -> Path:
        root = self._root()
        path = (root / key).resolve()
        if root != path and root not in path.parents:
            raise ValueError("file key escapes the storage root")
        return path

    def save(self, key: str, data: bytes) -> None:
        temporary: Path | None = None
        try:
            path = self._path(key)
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(path.name + ".part")
            temporary.write_bytes(data)
            temporary.replace(path)  # readers never see a half-written file
        except OSError as exc:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    logger.exception("Could not remove partial local object write")
            raise ObjectStoreError("local object write failed") from exc

    def read(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def signed_url(self, key: str, expires_in: int, filename: str) -> str:
        """A link to the API's own download route; the token is an HMAC over key + expiry."""
        return "/api/v1/files/download?token=" + make_token(key, int(time.time()) + expires_in, filename)


class S3Store:
    def __init__(self) -> None:
        self._client = None

    def _s3(self):
        if self._client is None:
            try:
                import boto3
                from botocore.config import Config
            except ImportError as exc:  # pragma: no cover - boto3 is a declared dependency
                raise ObjectStoreError("boto3 is not installed") from exc
            if not settings.s3_bucket:
                raise ObjectStoreError("S3_BUCKET is not configured")
            self._client = boto3.client(
                "s3",
                endpoint_url=settings.s3_endpoint_url or None,
                region_name=settings.s3_region or None,
                aws_access_key_id=settings.s3_access_key or None,
                aws_secret_access_key=settings.s3_secret_key or None,
                config=Config(s3={"addressing_style": settings.s3_addressing_style}, signature_version="s3v4"),
            )
        return self._client

    def save(self, key: str, data: bytes) -> None:
        try:
            from botocore.exceptions import BotoCoreError, ClientError
        except ImportError as exc:  # pragma: no cover - boto3 is a declared dependency
            raise ObjectStoreError("botocore is not installed") from exc

        try:
            client = self._s3()
            client.put_object(Bucket=settings.s3_bucket, Key=key, Body=data)
        except (BotoCoreError, ClientError) as exc:
            raise ObjectStoreError("S3 object write failed") from exc

    def read(self, key: str) -> bytes:
        try:
            return self._s3().get_object(Bucket=settings.s3_bucket, Key=key)["Body"].read()
        except self._s3().exceptions.NoSuchKey as exc:
            raise FileNotFoundError(key) from exc

    def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError

        try:
            self._s3().head_object(Bucket=settings.s3_bucket, Key=key)
            return True
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return False
            raise

    def delete(self, key: str) -> None:
        self._s3().delete_object(Bucket=settings.s3_bucket, Key=key)

    def signed_url(self, key: str, expires_in: int, filename: str) -> str:
        disposition = f"attachment; filename*=UTF-8''{quote(filename)}"
        return self._s3().generate_presigned_url(
            "get_object",
            Params={"Bucket": settings.s3_bucket, "Key": key, "ResponseContentDisposition": disposition,
                    "ResponseContentType": "application/octet-stream"},
            ExpiresIn=expires_in,
        )


# ---------------------------------------------------------------------------
# Tokens for the local store's download route.
# ---------------------------------------------------------------------------


def _sign(payload: str) -> str:
    digest = hmac.new(settings.auth_secret.encode(), b"file-download:" + payload.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def make_token(key: str, expires_at: int, filename: str) -> str:
    body = base64.urlsafe_b64encode(f"{key}\n{expires_at}\n{filename}".encode()).decode().rstrip("=")
    return f"{body}.{_sign(body)}"


def read_token(token: str) -> tuple[str, str] | None:
    """Return (key, filename) for a valid, unexpired token, else None."""
    body, _, signature = token.partition(".")
    if not body or not hmac.compare_digest(signature.encode(), _sign(body).encode()):
        return None
    try:
        key, expires_at, filename = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode().split("\n", 2)
        if int(expires_at) < time.time():
            return None
    except (ValueError, UnicodeDecodeError):
        return None
    return key, filename


_STORES: dict[tuple, ObjectStore] = {}


def get_store() -> ObjectStore:
    kind = settings.object_store
    if kind not in ("local", "s3"):
        raise ObjectStoreError(f"unknown OBJECT_STORE {kind!r}")
    cache_key = (kind, settings.file_storage_dir, settings.s3_bucket, settings.s3_endpoint_url)
    if cache_key not in _STORES:
        _STORES.clear()
        _STORES[cache_key] = S3Store() if kind == "s3" else LocalStore(settings.file_storage_dir)
    return _STORES[cache_key]


def signed_url_for(key: str, tenant_id: UUID, filename: str, expires_in: int | None = None) -> str:
    """A time-limited download link — only for a key that belongs to `tenant_id`."""
    assert_tenant_key(key, tenant_id)
    return get_store().signed_url(key, expires_in or settings.signed_url_ttl_seconds, filename)
