"""图片上传路由"""
import asyncio
from pathlib import Path

from fastapi import APIRouter, File, UploadFile, Depends
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_active_user, get_db_session
from common.models.user import User
from common.schemas.common import ApiResponse
from common.utils.image_storage import image_webdav_enabled, store_image_bytes
from common.utils.image_utils import image_manager
from common.utils.local_image_upload import ImageUploadError, read_image_with_size_check

router = APIRouter(tags=["upload"])


@router.post("/upload-image", response_model=ApiResponse)
async def upload_image(
    image: UploadFile = File(...),
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
):
    """上传图片（用于卡券等功能）"""
    try:
        logger.info(f"接收到图片上传请求: filename={image.filename}, user_id={current_user.id}")

        # 验证图片文件
        if not image.content_type or not image.content_type.startswith('image/'):
            logger.warning(f"无效的图片文件类型: {image.content_type}")
            return ApiResponse(
                success=False,
                message="请上传图片文件"
            )

        # 读取图片数据
        image_data = await read_image_with_size_check(image, image_manager.max_size)
        logger.info(f"读取图片数据成功，大小: {len(image_data)} bytes")

        # 保存图片
        if image_webdav_enabled():
            prepared = await asyncio.to_thread(image_manager.prepare_image, image_data)
            if prepared is None:
                return ApiResponse(success=False, message="图片格式或尺寸无效")
            stored = await store_image_bytes(
                prepared, Path(image_manager.upload_dir), "/static/uploads/images",
                owner_id=current_user.id,
                session=session,
            )
            image_url = stored.url
        else:
            image_url = image_manager.save_image(image_data, image.filename)
        if not image_url:
            logger.error("图片保存失败")
            return ApiResponse(
                success=False,
                message="图片保存失败"
            )

        logger.info(f"图片上传成功: {image_url}")

        return ApiResponse(
            success=True,
            message="图片上传成功",
            data={"image_url": image_url}
        )

    except ImageUploadError as exc:
        return ApiResponse(success=False, message=exc.message)
    except Exception as e:
        logger.error(f"图片上传失败: {e}")
        return ApiResponse(
            success=False,
            message=f"图片上传失败: {str(e)}"
        )
