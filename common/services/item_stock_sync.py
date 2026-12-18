"""按商品配置定时或手动同步已绑定外部货源的库存。"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from loguru import logger
from sqlalchemy import or_, select, update

from common.db.redis_client import distributed_lock
from common.db.session import async_session_maker
from common.models.item_stock_sync import ItemStockSync
from common.models.user import User, UserRole
from common.models.xy_account import XYAccount
from common.models.xy_catalog_item import XYCatalogItem
from common.models.xy_order import XYOrder
from common.services.card_api import CardApiError
from common.services.card_matcher import CardMatcher
from common.services.item_service import ItemService
from common.services.supplier_fulfillment import (
    query_supplier_stock, read_supplier_token, require_supplier,
    supplier_card_config, supplier_endpoint, validate_supplier_sku,
)
from common.services.xianyu_item_edit_mapper import map_edit_detail_to_form
from common.services.xianyu_item_edit_service import fetch_seller_item_snapshot, submit_seller_item_snapshot
from common.services.xianyu_seller_item_client import update_seller_item_price

DEFAULT_INTERVAL_SECONDS = 600
MIN_INTERVAL_SECONDS = 10
MAX_INTERVAL_SECONDS = 86400
MAX_STOCK = 999999


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def serialize_stock_sync(config: ItemStockSync | None) -> dict:
    return {
        "enabled": config.enabled if config else False,
        "interval_seconds": config.interval_seconds if config else DEFAULT_INTERVAL_SECONDS,
        "max_stock": config.max_stock if config else None,
        "last_run_at": config.last_run_at.replace(tzinfo=timezone.utc).isoformat() if config and config.last_run_at else None,
        "last_status": config.last_status if config else None,
        "last_message": config.last_message if config else None,
    }


async def get_or_create_stock_sync(session, item_pk: int) -> ItemStockSync:
    config = await session.get(ItemStockSync, item_pk)
    if config is None:
        # 同一个商品可能同时被两个管理请求首次配置。使用数据库唯一主键。
        from sqlalchemy.exc import IntegrityError
        try:
            async with session.begin_nested():
                config = ItemStockSync(item_pk=item_pk, enabled=False, interval_seconds=DEFAULT_INTERVAL_SECONDS)
                session.add(config)
                await session.flush()
        except IntegrityError:
            config = await session.get(ItemStockSync, item_pk)
    return config


def _sku_rows(snapshot: dict) -> list[dict]:
    """从实时平台快照读取每个 SKU，价格严格沿用平台当前分值。"""
    raw_rows = snapshot.get("itemSkuList") or []
    if not raw_rows:
        return [{"sku_id": None, "spec_name": None, "spec_value": None,
                 "price": Decimal(str(snapshot["itemPriceDTO"]["priceInCent"])) / 100,
                 "quantity": int(snapshot["quantity"])}]
    rows = []
    for raw in raw_rows:
        props = raw.get("propertyList") or []
        # 原卡券匹配协议只有一个规格名和值，双维度无法安全确定供货关系。
        if len(props) != 1:
            raise CardApiError("该商品含多个规格维度，无法按当前卡券匹配规则安全同步")
        prop = props[0]
        sku_id = str(raw.get("skuId") or "")
        if not sku_id or not prop.get("propertyText") or not prop.get("valueText"):
            raise CardApiError("平台规格信息不完整")
        rows.append({"sku_id": sku_id, "spec_name": prop["propertyText"], "spec_value": prop["valueText"],
                     "price": Decimal(str(raw["priceInCent"])) / 100, "quantity": int(raw["quantity"])})
    return rows


async def _supplier_for_row(session, item, row: dict, *, allow_internal: bool):
    matches = await CardMatcher(session).get_cards_by_item_id(
        item.item_id, row["spec_name"], row["spec_value"], user_id=item.owner_id,
    )
    external = [card for card in matches if card.get("card_source") == "own"
                and card.get("type") == "api" and supplier_card_config(card.get("api_config"))]
    if not external:
        return None
    if len(matches) != 1:
        raise CardApiError("同一商品规格存在多个可用卡券，无法确定库存来源")
    config = supplier_card_config(external[0]["api_config"])
    supplier = await require_supplier(session, item.owner_id, config.get("supplier_id"))
    endpoint = supplier_endpoint(supplier.endpoint, allow_internal=allow_internal)
    token = await read_supplier_token(session, endpoint, supplier.token_ciphertext)
    return (supplier.id, validate_supplier_sku(config), endpoint, token)


async def _verify_and_sync(session, item, account, config) -> str:
    args = {"account_id": account.account_id, "item_id": item.item_id, "owner_id": item.owner_id}
    cookie, snapshot, failure = await fetch_seller_item_snapshot(cookie=account.cookie, **args)
    if failure:
        raise CardApiError(failure.get("message") or "获取闲鱼库存失败")
    if str(snapshot.get("itemStatus")) != "0":
        raise CardApiError("闲鱼商品不在售，库存同步失败")
    rows = _sku_rows(snapshot)
    role = await session.scalar(select(User.role).where(User.id == item.owner_id))
    sources = [await _supplier_for_row(session, item, row, allow_internal=role == UserRole.ADMIN) for row in rows]
    if not any(sources):
        raise CardApiError("商品没有可同步库存的外部货源卡券")
    pending_statuses = ("pending_payment", "pending_ship", "pending", "paid", "待付款", "待发货")
    pending = await session.scalar(select(XYOrder.id).where(
        XYOrder.owner_id == item.owner_id, XYOrder.account_id == account.account_id,
        XYOrder.item_id == item.item_id, XYOrder.status.in_(pending_statuses),
    ).limit(1))
    # 同一货源 SKU 可能关联多个规格，只查询一次。未绑定外部货源的规格保持平台原值。
    stock_cache = {}
    desired = []
    capped_by_pending = False
    for row, source in zip(rows, sources):
        quantity = row["quantity"]
        if source:
            supplier_id, sku, endpoint, token = source
            key = (supplier_id, sku)
            if key not in stock_cache:
                stock_cache[key] = await query_supplier_stock(endpoint, token, sku)
            quantity = min(stock_cache[key], config.max_stock if config.max_stock is not None else MAX_STOCK)
            if pending and quantity > row["quantity"]:
                quantity = row["quantity"]
                capped_by_pending = True
        desired.append(quantity)
    if all(row["quantity"] == value for row, value in zip(rows, desired)):
        if len(rows) == 1 and rows[0]["sku_id"] is None and desired[0] == 0:
            raise CardApiError("单规格库存已售罄，库存同步失败")
        await _refresh_catalog_inventory(session, account, item, rows)
        return "库存一致；待付款或待发货订单存在，暂缓增加库存" if capped_by_pending else "库存一致，无需更新"
    if rows[0]["sku_id"] is None and desired[0] == 0:
        raise CardApiError("单规格上游库存为零，闲鱼不支持直接设置零库存")
    if rows[0]["sku_id"] is not None and any(value == 0 for value in desired):
        # 改价接口拒绝任何零库存；仅提交部分 SKU 会删除未提交规格。
        # 已实测完整商品编辑可保存零库存，并保留所有其他规格。
        form = map_edit_detail_to_form(snapshot)
        if len(form["sku_rows"]) != len(rows):
            raise CardApiError("平台规格不完整，无法安全编辑")
        for form_row, quantity in zip(form["sku_rows"], desired):
            form_row["stock"] = quantity
        result = await submit_seller_item_snapshot(cookie=cookie, item_data=form, snapshot=snapshot, **args)
    elif rows[0]["sku_id"] is None:
        result = await update_seller_item_price(cookie=cookie, single={"price": float(rows[0]["price"]), "quantity": desired[0]}, **args)
    else:
        # 整个 SKU 列表必须提交，且沿用逐项平台价格。
        payload = [{"sku_id": row["sku_id"], "price": float(row["price"]), "quantity": quantity}
                   for row, quantity in zip(rows, desired)]
        result = await update_seller_item_price(cookie=cookie, sku_list=payload, **args)
    if not result.get("success"):
        raise CardApiError(result.get("message") or "闲鱼库存更新失败")
    # 对平台实际结果做回读，验证库存及规格均未被误改。
    latest_cookie = result.get("cookies_str") or cookie
    _, actual, failure = await fetch_seller_item_snapshot(cookie=latest_cookie, **args)
    if failure:
        raise CardApiError("库存请求已提交，但平台库存回读失败")
    actual_rows = _sku_rows(actual)
    expected = {(row["spec_name"], row["spec_value"]): (row["price"], qty) for row, qty in zip(rows, desired)}
    observed = {(row["spec_name"], row["spec_value"]): (row["price"], row["quantity"]) for row in actual_rows}
    if observed != expected:
        raise CardApiError("平台回读库存或规格与提交值不一致，请核实")
    await _refresh_catalog_inventory(session, account, item, actual_rows)
    suffix = "；存在待处理订单，暂缓增加库存" if capped_by_pending else ""
    return f"库存同步成功，当前库存 {sum(desired)}{suffix}"


async def _refresh_catalog_inventory(session, account, item, rows):
    """平台编辑可能重建 SKU ID，按规格回读后更新本地缓存。"""
    import json
    await session.refresh(item)
    metadata = dict(item.metadata_json or {})
    try:
        detail = json.loads(metadata.get("detail") or "{}")
    except (TypeError, ValueError):
        detail = {}
    if not isinstance(detail, dict):
        detail = {}
    # 复用原商品服务的本地库存/价格计算；先补齐平台真实规格标识。
    if rows[0]["sku_id"] is not None:
        previous = {str(sku.get("sku_id")): sku for sku in detail.get("idle_item_sku_list", []) if isinstance(sku, dict)}
        detail["idle_item_sku_list"] = [{**previous.get(row["sku_id"], {}),
                                         "sku_id": row["sku_id"], "price": str(row["price"]),
                                         "quantity": row["quantity"], "specs": [{"name": row["spec_name"], "value": row["spec_value"]}]}
                                        for row in rows]
    else:
        detail["idle_item_sku_list"] = []
    metadata["detail"] = json.dumps(detail, ensure_ascii=False)
    item.metadata_json = metadata
    service = ItemService(session)
    if rows[0]["sku_id"] is None:
        await service._apply_local_price_change(account, item.item_id, {"price": float(rows[0]["price"]), "quantity": rows[0]["quantity"]}, None)
    else:
        await service._apply_local_price_change(account, item.item_id, None, rows)


async def run_stock_sync(item_pk: int, *, manual: bool = False) -> dict:
    """手动与定时任务共用执行入口，加锁并持久化最近执行结果。"""
    async with distributed_lock(f"item_stock_sync:{item_pk}", expire=300, blocking=False) as lock:
        if not lock.is_locked:
            return {"success": False, "message": "库存同步正在执行，请稍后重试"}
        async with async_session_maker() as session:
            config = await get_or_create_stock_sync(session, item_pk)
            now = utc_now()
            if not manual and ((not config.enabled and config.last_status != "queued") or config.next_run_at is None or config.next_run_at > now):
                return {"success": True, "message": "尚未到同步时间"}
            config.last_status = "running"
            config.last_run_at = now
            config.next_run_at = now + timedelta(seconds=config.interval_seconds) if config.enabled else None
            await session.commit()
            try:
                item = await session.get(XYCatalogItem, item_pk)
                account = await session.get(XYAccount, item.account_pk) if item else None
                if not item or not account or account.owner_id != item.owner_id or account.status != "active":
                    raise CardApiError("商品账号未启用或商品不存在")
                message = await _verify_and_sync(session, item, account, config)
                status = "success"
            except CardApiError as exc:
                await session.rollback()
                message, status = str(exc), "failed"
            except Exception as exc:
                await session.rollback()
                logger.warning("商品库存同步异常，商品记录 ID={}，异常类型={}", item_pk, type(exc).__name__)
                message, status = "库存同步异常，请稍后重试", "failed"
            await session.execute(update(ItemStockSync).where(ItemStockSync.item_pk == item_pk).values(
                last_status=status, last_message=message[:500],
            ))
            await session.commit()
            logger.info("商品库存同步: 商品记录 ID={}，状态={}，{}", item_pk, status, message[:500])
            return {"success": status == "success", "message": message}


async def stock_sync_loop():
    """每 5 秒检查数据库中的到期商品；间隔由商品级配置决定。"""
    while True:
        try:
            async with async_session_maker() as session:
                ids = list((await session.scalars(select(ItemStockSync.item_pk).join(
                    XYCatalogItem, XYCatalogItem.id == ItemStockSync.item_pk,
                ).join(XYAccount, XYAccount.id == XYCatalogItem.account_pk).where(
                    or_(ItemStockSync.enabled.is_(True), ItemStockSync.last_status == "queued"),
                    ItemStockSync.next_run_at <= utc_now(), XYAccount.status == "active",
                ).order_by(ItemStockSync.next_run_at).limit(50))).all())
            for item_pk in ids:
                await run_stock_sync(item_pk)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("库存同步调度异常: {}", type(exc).__name__)
        await asyncio.sleep(5)


async def schedule_stock_sync_after_delivery(owner_id: int, account_id: str, item_id: str):
    """发货完成后让已开启同步的商品尽快复查，不阻塞或重复取码。"""
    try:
        async with async_session_maker() as session:
            item_pks = select(XYCatalogItem.id).join(XYAccount, XYAccount.id == XYCatalogItem.account_pk).where(
                XYCatalogItem.owner_id == owner_id, XYAccount.account_id == account_id, XYCatalogItem.item_id == item_id,
            )
            await session.execute(update(ItemStockSync).where(ItemStockSync.item_pk.in_(item_pks),
                ItemStockSync.enabled.is_(True)).values(next_run_at=utc_now()))
            await session.commit()
    except Exception as exc:
        logger.warning("安排发货后库存校验失败: {}", type(exc).__name__)
