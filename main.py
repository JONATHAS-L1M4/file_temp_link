import base64
import os
import secrets
import time
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
import mimetypes

try:
    import redis
except Exception:  # pragma: no cover
    redis = None


def _env_flag(name: str, default: str = "true") -> bool:
    value = os.getenv(name, default).strip().lower()
    return value in {"1", "true", "yes", "y", "on"}


docs_enabled = _env_flag("ENABLE_DOCS", "true")
openapi_enabled = _env_flag("ENABLE_OPENAPI", "true")

app = FastAPI(
    title="Temporary File Host",
    docs_url="/docs" if docs_enabled else None,
    redoc_url="/redocs" if docs_enabled else None,
    openapi_url="/openapi.json" if openapi_enabled else None,
)

TTL_SECONDS = int(os.getenv("FILE_TTL_SECONDS", "120"))
REDIS_URL = os.getenv("REDIS_URL")
DEFAULT_EXTENSION = os.getenv("DEFAULT_EXTENSION", "mp3").lstrip(".").lower()

_memory_store = {}
_redis_client = None

if REDIS_URL and redis:
    _redis_client = redis.Redis.from_url(REDIS_URL, decode_responses=False)


class UploadRequest(BaseModel):
    base64_data: str
    filename: Optional[str] = None
    content_type: Optional[str] = "audio/mpeg"


def _strip_data_prefix(data: str) -> str:
    if "," in data and data.strip().lower().startswith("data:"):
        return data.split(",", 1)[1]
    return data


def _extract_extension(filename: str) -> str:
    base = os.path.basename(filename)
    _, ext = os.path.splitext(base)
    return ext.lstrip(".").lower()


def _extension_from_content_type(content_type: str) -> str:
    if not content_type:
        return ""
    base_type = content_type.split(";")[0].strip().lower()
    if base_type == "audio/mp3":
        base_type = "audio/mpeg"
    ext = mimetypes.guess_extension(base_type)
    if not ext:
        return ""
    return ext.lstrip(".").lower()


def _strip_extension(token_with_ext: str) -> str:
    if "." not in token_with_ext:
        return token_with_ext
    return token_with_ext.rsplit(".", 1)[0]


def _store_file(token: str, data: bytes, content_type: str, filename: str) -> None:
    if _redis_client:
        key = f"file:{token}"
        _redis_client.hset(
            key,
            mapping={
                "content_type": content_type.encode("utf-8"),
                "filename": filename.encode("utf-8"),
                "data": data,
            },
        )
        _redis_client.expire(key, TTL_SECONDS)
        return

    expires_at = time.time() + TTL_SECONDS
    _memory_store[token] = (data, content_type, filename, expires_at)


def _get_file(token: str):
    if _redis_client:
        key = f"file:{token}"
        file_map = _redis_client.hgetall(key)
        if not file_map:
            return None
        return (
            file_map.get(b"data"),
            file_map.get(b"content_type", b"application/octet-stream").decode("utf-8"),
            file_map.get(b"filename", b"file").decode("utf-8"),
        )

    entry = _memory_store.get(token)
    if not entry:
        return None
    data, content_type, filename, expires_at = entry
    if time.time() > expires_at:
        _memory_store.pop(token, None)
        return None
    return data, content_type, filename


@app.post("/upload")
async def upload_audio(payload: UploadRequest, request: Request):
    try:
        raw = _strip_data_prefix(payload.base64_data)
        data = base64.b64decode(raw, validate=True)
    except Exception:
        raise HTTPException(status_code=400, detail="base64 invalido")

    token = secrets.token_urlsafe(16)
    content_type = payload.content_type or "application/octet-stream"
    filename = payload.filename
    ext = _extract_extension(filename) if filename else ""
    if not ext:
        ext = _extension_from_content_type(content_type)
    if not ext:
        ext = DEFAULT_EXTENSION
    if filename:
        safe_name = os.path.basename(filename)
        filename = safe_name
    else:
        filename = f"audio.{ext}" if ext else "audio"
    _store_file(token, data, content_type, filename)

    suffix = f".{ext}" if ext else ""
    url = str(request.base_url) + f"files/{token}{suffix}"
    return {"url": url, "expires_in": TTL_SECONDS}


@app.get("/files/{token}")
async def get_file(token: str):
    file_data = _get_file(_strip_extension(token))
    if not file_data:
        raise HTTPException(status_code=404, detail="arquivo nao encontrado ou expirado")

    data, content_type, filename = file_data
    headers = {"Content-Disposition": f'inline; filename="{filename}"'}
    return Response(content=data, media_type=content_type, headers=headers)


@app.get("/health")
async def health():
    return {"status": "ok"}
