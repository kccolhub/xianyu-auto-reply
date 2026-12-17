"""按已付款的闲鱼订单向 Nodus 取码。"""
from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any

import aiohttp
from yarl import URL

from common.core.config import get_settings
from common.services.card_api import CardApiConfigurationError, CardApiError


def nodus_card_config(value: Any) -> dict[str, Any] | None:
    """识别卡券数据库中的 JSON 字符串和前端传入的对象。"""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return value if isinstance(value, dict) and value.get("provider") == "nodus" else None


def validate_nodus_sku(config: dict[str, Any]) -> str:
    sku = config.get("supplier_sku")
    if not isinstance(sku, str) or not sku.strip() or len(sku.strip()) > 128:
        raise CardApiConfigurationError("Nodus 货源 SKU 必须为 1–128 个字符")
    return sku.strip()


async def allocate_nodus_code(
    *,
    sku: str,
    account_id: str,
    order_id: str,
    item_id: str,
    unit_index: int,
) -> str:
    settings = get_settings()
    try:
        base_url = URL(settings.nodus_base_url)
    except ValueError:
        raise CardApiConfigurationError("Nodus 服务地址无效") from None
    token = settings.nodus_api_token.strip()
    if (
        base_url.scheme not in {"http", "https"} or not base_url.host
        or base_url.user is not None or base_url.query_string or base_url.fragment or not token
    ):
        raise CardApiConfigurationError("请配置有效的 NODUS_BASE_URL 和 NODUS_API_TOKEN")

    allocation = json.dumps(["xianyu", account_id, order_id, unit_index], separators=(",", ":"))
    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": hashlib.sha256(allocation.encode()).hexdigest(),
    }
    payload = {
        "channel": "xianyu",
        "account_id": account_id,
        "order_id": order_id,
        "item_id": item_id,
        "sku": sku,
        "unit_index": unit_index,
    }
    endpoint = base_url / "api/v1/fulfillments/allocate"
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session:
        for attempt in range(2):
            try:
                async with session.post(endpoint, json=payload, headers=headers, allow_redirects=False) as response:
                    if response.status in (200, 201):
                        try:
                            code = (await response.json())["data"]["code"]
                        except (ValueError, KeyError, TypeError, aiohttp.ContentTypeError):
                            raise CardApiError("Nodus 取码响应格式无效") from None
                        if not isinstance(code, str) or not code.strip():
                            raise CardApiError("Nodus 取码响应缺少卡密")
                        return code
                    if response.status == 409:
                        raise CardApiError("Nodus 拒绝取码，请检查货源库存和原订单分配")
                    if response.status not in (408, 429) and response.status < 500:
                        raise CardApiError(f"Nodus 取码失败（HTTP {response.status}）")
            except (aiohttp.ClientError, asyncio.TimeoutError):
                pass
            if attempt == 0:
                await asyncio.sleep(0.25)
    raise CardApiError("Nodus 取码暂时失败，重试将沿用原订单的取码键")
