"""Key providers for envelope encryption (T-120, NFR-008).

A `KeyProvider` wraps and unwraps data-encryption keys (DEKs); it never sees application data. `local` keeps master keys
in the environment (development and small installs); `vault_transit` delegates to a HashiCorp Vault / OpenBao Transit
engine, so the master key never leaves it. A cloud KMS adapter is added once the production region decides it.

Wrapped DEKs are self-describing strings: `local:{master_version}:{token}` or Vault's own `vault:v{n}:…`.
"""

import base64
import hashlib
from typing import Protocol

import httpx
from cryptography.fernet import Fernet, InvalidToken

from zhideck.config import settings


class KmsError(RuntimeError):
    """Raised without key material or plaintext in the message."""


class KeyProvider(Protocol):
    def encrypt_dek(self, dek: bytes, key_ref: str | None = None) -> str: ...
    def decrypt_dek(self, wrapped: str, key_ref: str | None = None) -> bytes: ...
    def rewrap(self, wrapped: str, key_ref: str | None = None) -> str:
        """Wrap again under the newest master key without exposing the DEK to the caller."""
        ...
    def rotate(self) -> str:
        """Make a new master key version current; returns its label. Data and DEKs are untouched until `rewrap`."""
        ...
    def current_version(self) -> str: ...
    def version_of(self, wrapped: str) -> str: ...


def _fernet_for(secret: str) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest()))


class LocalProvider:
    def __init__(self, spec: str | None = None) -> None:
        spec = settings.kms_local_keys if spec is None else spec
        self._keys: dict[int, str] = {}
        for part in filter(None, (item.strip() for item in spec.split(","))):
            version, _, secret = part.partition(":")
            if not version.isdigit() or not secret:
                raise KmsError("KMS_LOCAL_KEYS must look like '2:secret,1:older-secret'")
            self._keys[int(version)] = secret
        if not self._keys:  # development default: the same secret the Fernet scheme used before T-120
            self._keys[1] = settings.model_credentials_secret

    def current_version(self) -> str:
        return str(max(self._keys))

    def version_of(self, wrapped: str) -> str:
        return wrapped.split(":", 2)[1] if wrapped.startswith("local:") else ""

    def encrypt_dek(self, dek: bytes, key_ref: str | None = None) -> str:
        version = max(self._keys)
        return f"local:{version}:" + _fernet_for(self._keys[version]).encrypt(dek).decode("ascii")

    def decrypt_dek(self, wrapped: str, key_ref: str | None = None) -> bytes:
        try:
            _, version, token = wrapped.split(":", 2)
            return _fernet_for(self._keys[int(version)]).decrypt(token.encode("ascii"))
        except (ValueError, KeyError, InvalidToken):
            raise KmsError("data key cannot be unwrapped: wrong or missing master key") from None

    def rewrap(self, wrapped: str, key_ref: str | None = None) -> str:
        return self.encrypt_dek(self.decrypt_dek(wrapped, key_ref), key_ref)

    def rotate(self) -> str:
        # The environment is the source of truth: an operator adds "n+1:new-secret" to KMS_LOCAL_KEYS and restarts. This
        # reports whether that has happened, so the rotation job can refuse to claim a rotation that did not take place.
        return self.current_version()


class VaultTransitProvider:
    """Vault / OpenBao Transit: `encrypt`, `decrypt`, `rewrap` and `keys/<name>/rotate`. `key_ref` overrides the key name,
    which is how a customer-owned key wraps one tenant's DEK (enterprise plan)."""

    def __init__(self, client: httpx.Client | None = None) -> None:
        if not settings.vault_addr or not settings.vault_token:
            raise KmsError("VAULT_ADDR and VAULT_TOKEN are required for KMS_PROVIDER=vault_transit")
        self._client = client or httpx.Client(timeout=settings.integration_timeout_seconds)
        self._base = settings.vault_addr.rstrip("/") + "/v1/transit"

    def _post(self, path: str, body: dict | None = None) -> dict:
        try:
            response = self._client.post(
                f"{self._base}/{path}", json=body or {}, headers={"X-Vault-Token": settings.vault_token}
            )
        except httpx.HTTPError as exc:
            raise KmsError(f"vault unreachable: {exc.__class__.__name__}") from None
        if response.status_code >= 400:
            raise KmsError(f"vault returned {response.status_code}")
        return response.json().get("data") or {}

    def _name(self, key_ref: str | None) -> str:
        return key_ref or settings.vault_transit_key

    def encrypt_dek(self, dek: bytes, key_ref: str | None = None) -> str:
        data = self._post(f"encrypt/{self._name(key_ref)}", {"plaintext": base64.b64encode(dek).decode("ascii")})
        return data["ciphertext"]

    def decrypt_dek(self, wrapped: str, key_ref: str | None = None) -> bytes:
        data = self._post(f"decrypt/{self._name(key_ref)}", {"ciphertext": wrapped})
        return base64.b64decode(data["plaintext"])

    def rewrap(self, wrapped: str, key_ref: str | None = None) -> str:
        return self._post(f"rewrap/{self._name(key_ref)}", {"ciphertext": wrapped})["ciphertext"]

    def rotate(self) -> str:
        self._post(f"keys/{self._name(None)}/rotate")
        return self.current_version()

    def current_version(self) -> str:
        try:
            response = self._client.get(f"{self._base}/keys/{self._name(None)}", headers={"X-Vault-Token": settings.vault_token})
            return f"v{response.json()['data']['latest_version']}"
        except (httpx.HTTPError, KeyError, ValueError):
            raise KmsError("cannot read the vault key version") from None

    def version_of(self, wrapped: str) -> str:
        parts = wrapped.split(":")
        return parts[1] if len(parts) > 2 and parts[0] == "vault" else ""


_PROVIDERS: dict[tuple, KeyProvider] = {}


def get_provider() -> KeyProvider:
    kind = settings.kms_provider
    cache_key = (kind, settings.kms_local_keys, settings.vault_addr, settings.vault_transit_key, settings.model_credentials_secret)
    if cache_key not in _PROVIDERS:
        if kind == "local":
            provider: KeyProvider = LocalProvider()
        elif kind == "vault_transit":
            provider = VaultTransitProvider()
        else:
            raise KmsError(f"unknown KMS_PROVIDER {kind!r}")
        _PROVIDERS.clear()
        _PROVIDERS[cache_key] = provider
    return _PROVIDERS[cache_key]
