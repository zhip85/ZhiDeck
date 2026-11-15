"""Download route for signed links of the local object store (T-121). The token is the credential: it names one key,
expires, and is signed by the server, so no session is needed (an S3 store hands out its own presigned URLs instead)."""

from urllib.parse import quote

from fastapi import APIRouter
from fastapi.responses import Response

from beework import object_store
from beework.api.conventions import ApiError

router = APIRouter(tags=["files"])


@router.get("/files/download")
def download(token: str) -> Response:
    claims = object_store.read_token(token)
    if claims is None:
        raise ApiError(403, "files.invalid_link", "下载链接无效或已过期")
    key, filename = claims
    store = object_store.get_store()
    if not store.exists(key):
        raise ApiError(404, "files.not_found", "文件不存在")
    return Response(
        content=store.read(key),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
            "Cache-Control": "private, no-store",
        },
    )
