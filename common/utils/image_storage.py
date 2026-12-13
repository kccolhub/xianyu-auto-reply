"""Storage for reusable images, with SFTPGo WebDAV and local development support."""

from __future__ import annotations

import asyncio
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from fastapi import UploadFile
from loguru import logger
from sqlalchemy import delete
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from common.core.config import get_settings
from common.db.session import async_session_maker
from common.models.image_upload import ImageUpload
from common.utils.local_image_upload import (
    DEFAULT_MAX_SIZE,
    ImageUploadError,
    read_image_with_size_check,
    save_image_bytes,
    save_uploaded_image,
    sniff_image_ext,
    validate_image_content_type,
)

_IMAGE_TYPES = {
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}
_TIMEOUT = 30.0
_OBJECT_PREFIX = re.compile(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*")
_IMAGE_NAME = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\.(jpg|png|gif|webp|bmp)"
)


@dataclass(frozen=True)
class StoredImage:
    url: str
    filepath: Path | None = None
    webdav_name: str | None = None
    object_key: str | None = None

    async def discard(self, session: AsyncSession | None = None) -> None:
        """清理未写入业务记录的上传对象。"""
        if self.webdav_name is not None:
            async with _webdav_client() as client:
                removed = await _discard_webdav(client, self.webdav_name)
            if removed:
                try:
                    async with _upload_transaction(session) as db:
                        await db.execute(delete(ImageUpload).where(ImageUpload.object_key == self.object_key))
                except SQLAlchemyError as exc:
                    logger.warning("清理图片上传记录失败: object={} error={}", self.object_key, type(exc).__name__)
        elif self.filepath is not None:
            try:
                await asyncio.to_thread(self.filepath.unlink, missing_ok=True)
            except OSError as exc:
                logger.warning("清理未保存的本地图片失败: {}", type(exc).__name__)


def image_webdav_enabled() -> bool:
    return bool(get_settings().image_webdav_url)


@asynccontextmanager
async def _upload_transaction(session: AsyncSession | None):
    if session is None:
        async with async_session_maker.begin() as db:
            yield db
    else:
        try:
            yield session
            await session.commit()
        except BaseException:
            await session.rollback()
            raise


def _endpoint(value: str, *, https_only: bool = False) -> httpx.URL:
    parts = urlsplit(value)
    if (
        parts.scheme not in ({"https"} if https_only else {"http", "https"})
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or "?" in value
        or "#" in value
    ):
        raise ValueError("invalid WebDAV endpoint")
    return httpx.URL(value)


def _webdav_client() -> httpx.AsyncClient:
    settings = get_settings()
    return httpx.AsyncClient(
        auth=httpx.BasicAuth(settings.image_webdav_username, settings.image_webdav_password),
        timeout=_TIMEOUT,
        follow_redirects=False,
        trust_env=False,
    )


def _webdav_file_url(name: str) -> str:
    return f"{get_settings().image_webdav_url.rstrip('/')}/{name}"


async def _discard_webdav(client: httpx.AsyncClient, name: str) -> bool:
    try:
        response = await client.delete(_webdav_file_url(name))
        if response.status_code != 404:
            response.raise_for_status()
        return True
    except httpx.HTTPError as exc:
        logger.warning("清理未保存的 WebDAV 图片失败: object={} error={}", name, type(exc).__name__)
        return False


def _upload_error(message: str) -> ImageUploadError:
    return ImageUploadError(message, status_code=502)


def _on_cdn_origin(url: httpx.URL, origin: httpx.URL) -> bool:
    return origin.path == "/" and url.copy_with(path="/") == origin.copy_with(path="/")


def _verified_public_url(headers: httpx.Headers, name: str, origin: httpx.URL, prefix: str) -> str:
    keys = headers.get_list("X-Upload-Object-Key")
    urls = headers.get_list("X-Upload-Public-URL")
    expected_key = f"{prefix}/{name}"
    if keys != [expected_key] or len(urls) != 1:
        raise ValueError("unexpected WebDAV upload metadata")
    public_url = _endpoint(urls[0], https_only=True)
    if not _on_cdn_origin(public_url, origin) or public_url.path != f"/{expected_key}":
        raise ValueError("unexpected WebDAV public URL")
    return str(public_url)


def is_webdav_image_url(value: str) -> bool:
    """识别本应用上传到 SFTPGo 的图片地址。"""
    settings = get_settings()
    try:
        url = _endpoint(value, https_only=True)
        origin = _endpoint(settings.image_webdav_cdn_origin, https_only=True)
    except (ValueError, httpx.InvalidURL):
        return False
    prefix = settings.image_webdav_object_prefix
    name = url.path.rsplit("/", 1)[-1]
    return (
        _on_cdn_origin(url, origin)
        and _OBJECT_PREFIX.fullmatch(prefix) is not None
        and _IMAGE_NAME.fullmatch(name) is not None
        and url.path == f"/{prefix}/{name}"
    )


async def _store_webdav(content: bytes, owner_id: int, session: AsyncSession | None) -> StoredImage:
    ext = sniff_image_ext(content)
    if ext not in _IMAGE_TYPES:
        raise ImageUploadError("图片格式不受支持（仅支持 JPG/PNG/GIF/WEBP/BMP）")

    name = f"{uuid4()}{ext}"
    settings = get_settings()
    try:
        _endpoint(settings.image_webdav_url)
        origin = _endpoint(settings.image_webdav_cdn_origin, https_only=True)
        prefix = settings.image_webdav_object_prefix
        object_key = f"{prefix}/{name}"
        if (
            origin.path != "/" or _OBJECT_PREFIX.fullmatch(prefix) is None
            or len(object_key) > 255
            or not settings.image_webdav_username or ":" in settings.image_webdav_username
            or not settings.image_webdav_password
        ):
            raise ValueError("invalid image storage configuration")
    except (ValueError, httpx.InvalidURL) as exc:
        raise _upload_error("图片存储配置无效") from exc

    content_type = _IMAGE_TYPES[ext]
    async with _webdav_client() as client:
        try:
            response = await client.put(
                _webdav_file_url(name),
                content=content,
                headers={"Content-Type": content_type, "If-None-Match": "*"},
            )
        except httpx.HTTPError as exc:
            logger.warning("连接 WebDAV 图片存储失败: {}", type(exc).__name__)
            raise _upload_error("图片存储服务暂不可用") from exc

        if not response.is_success:
            logger.warning("WebDAV 图片上传失败: status={}", response.status_code)
            raise _upload_error("图片上传失败，请检查存储服务配置")
        try:
            url = _verified_public_url(response.headers, name, origin, prefix)
            if len(url) > 512:
                raise ValueError("public URL is too long")
        except (ValueError, httpx.InvalidURL) as exc:
            await _discard_webdav(client, name)
            raise _upload_error("存储服务未返回有效的图片 CDN 地址") from exc
        try:
            async with _upload_transaction(session) as db:
                db.add(ImageUpload(
                    object_key=object_key, cdn_url=url, owner_id=owner_id,
                    content_type=content_type, size_bytes=len(content),
                ))
        except SQLAlchemyError as exc:
            await _discard_webdav(client, name)
            logger.warning("保存图片上传记录失败: object={} error={}", object_key, type(exc).__name__)
            raise ImageUploadError("保存图片上传记录失败，请稍后重试", status_code=503) from exc
        return StoredImage(url=url, webdav_name=name, object_key=object_key)


async def store_uploaded_image(
    image: UploadFile,
    upload_dir: str | Path,
    url_prefix: str,
    *,
    owner_id: int,
    session: AsyncSession | None = None,
    filename_prefix: str = "",
    short_uuid: bool = False,
    validate_size: bool = True,
) -> StoredImage:
    if image_webdav_enabled():
        validate_image_content_type(image)
        content = await read_image_with_size_check(image, DEFAULT_MAX_SIZE if validate_size else 0)
        return await _store_webdav(content, owner_id, session)

    filepath, filename, _ = await save_uploaded_image(
        image, upload_dir, filename_prefix=filename_prefix,
        short_uuid=short_uuid, validate_size=validate_size,
    )
    return StoredImage(url=f"{url_prefix}/{filename}", filepath=filepath)


async def store_image_bytes(
    content: bytes,
    upload_dir: str | Path,
    url_prefix: str,
    *,
    owner_id: int,
    session: AsyncSession | None = None,
    filename_prefix: str = "",
    short_uuid: bool = False,
) -> StoredImage:
    if image_webdav_enabled():
        if len(content) > DEFAULT_MAX_SIZE:
            raise ImageUploadError("图片大小不能超过5MB")
        return await _store_webdav(content, owner_id, session)

    filepath, filename = await save_image_bytes(
        content, upload_dir, filename_prefix=filename_prefix, short_uuid=short_uuid,
    )
    return StoredImage(url=f"{url_prefix}/{filename}", filepath=filepath)
