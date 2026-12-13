"""Records for images uploaded to shared storage."""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from common.db.base_class import Base


class ImageUpload(Base):
    __tablename__ = "xy_image_uploads"

    object_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    cdn_url: Mapped[str] = mapped_column(String(512))
    owner_id: Mapped[int] = mapped_column(BigInteger, index=True)
    content_type: Mapped[str] = mapped_column(String(32))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(), server_default=func.now())
