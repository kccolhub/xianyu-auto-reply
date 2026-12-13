"""消息过滤规则。"""
from sqlalchemy import Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from common.db.base_class import Base, TimestampMixin


class MessageFilter(TimestampMixin, Base):
    __tablename__ = "xy_message_filters"
    __table_args__ = (
        UniqueConstraint("account_id", "keyword", "filter_type", name="uk_account_keyword_type"),
        Index("idx_message_filter_account_id", "account_id"),
        Index("idx_message_filter_keyword", "keyword"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[str] = mapped_column(String(80), nullable=False)
    keyword: Mapped[str] = mapped_column(String(255), nullable=False)
    filter_type: Mapped[str] = mapped_column(String(20), nullable=False)
    enabled: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
