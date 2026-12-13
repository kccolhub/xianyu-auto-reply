"""激活码生成日志。"""
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from common.db.base_class import Base


class ActivationLog(Base):
    __tablename__ = "xy_activation_logs"
    __table_args__ = (
        Index("idx_activation_machine_type_time", "machine_id", "code_type", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    machine_id: Mapped[str] = mapped_column(String(32), nullable=False)
    code_type: Mapped[str] = mapped_column(String(20), nullable=False)
    generated_code: Mapped[str] = mapped_column(String(255), nullable=False)
    days: Mapped[int] = mapped_column(Integer, nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(), server_default=func.now())
