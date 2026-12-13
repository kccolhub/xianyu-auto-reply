"""静态文件及受保护的人脸验证截图响应。"""
from __future__ import annotations

from os.path import normcase
from pathlib import Path

from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response
from starlette.types import Scope

from app.core.config import get_settings
from app.core.face_screenshot_response import protected_face_screenshot_response

STATIC_ROOT = Path(get_settings().static_dir).resolve()
NO_STORE = {"Cache-Control": "no-store"}


class ProtectedStaticFiles(StaticFiles):
    """通过鉴权提供验证截图，并拒绝已下线的群二维码路径。"""

    async def get_response(self, path: str, scope: Scope) -> Response:
        parts = Path(normcase(path)).parts
        original_parts = Path(path).parts
        if parts and parts[0].casefold() == "qrcode":
            return Response(status_code=404, headers=NO_STORE)
        if tuple(part.casefold() for part in parts[:2]) == ("uploads", "face"):
            filename = original_parts[2] if len(original_parts) == 3 else ""
            return await protected_face_screenshot_response(filename, scope)
        if any(part.casefold().startswith("face_verify_") for part in parts):
            return Response(status_code=404, headers=NO_STORE)
        full_path, _ = await run_in_threadpool(self.lookup_path, path)
        if full_path:
            resolved = Path(full_path).resolve()
            for directory in self.all_directories:
                root = Path(directory)
                if any(resolved.is_relative_to((root / private).resolve()) for private in ("uploads/face", "qrcode")):
                    return Response(status_code=404, headers=NO_STORE)
        return await super().get_response(path, scope)
