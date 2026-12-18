"""Backend entry points for the shared seller item editing service."""
from app.core.paths import STATIC_ROOT
from common.services.xianyu_item_edit_service import (
    edit_seller_item as _edit_seller_item,
    fetch_seller_item_edit_detail,
    fetch_seller_item_snapshot as _fetch_edit_detail,
)


async def edit_seller_item(*, static_root=None, **kwargs):
    return await _edit_seller_item(static_root=static_root or STATIC_ROOT, **kwargs)
