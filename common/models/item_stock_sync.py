"""商品级外部货源库存同步配置及最近执行结果。"""
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from common.db.base_class import Base


class ItemStockSync(Base):
    __tablename__ = "xy_item_stock_sync"

    item_pk: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=600)
    max_stock: Mapped[int | None] = mapped_column(Integer, nullable=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(), index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime())
    last_status: Mapped[str | None] = mapped_column(String(32))
    last_message: Mapped[str | None] = mapped_column(String(500))
