"""外部供货卡券的配置、凭证及逐张取码协议。"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import re
import socket
from typing import Any

import aiohttp
from aiohttp.resolver import ThreadedResolver
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from yarl import URL

from common.models.system_setting import SystemSetting
from common.models.external_supplier import ExternalSupplier
from common.services.card_api import CardApiConfigurationError, CardApiError
from common.services.supplier_proof import proof_template
from common.utils.security import is_weak_jwt_secret


def supplier_card_config(value: Any) -> dict[str, Any] | None:
    """读取数据库 JSON 字符串或已解析的卡券配置。"""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return value if isinstance(value, dict) and value.get("provider") in ("external", "nodus") else None


def supplier_public_config(config: dict[str, Any]) -> dict[str, Any]:
    template = proof_template(config)
    return {
        "provider": "external",
        "supplier_id": config.get("supplier_id"),
        "supplier_sku": config.get("supplier_sku"),
        **({"shipping_proof_template": template} if template else {}),
    }


async def require_supplier(session, user_id: int, supplier_id: Any, *, enabled: bool = True, lock: bool = False) -> ExternalSupplier:
    if type(supplier_id) is not int or supplier_id <= 0:
        raise CardApiConfigurationError("请选择外部货源")
    statement = select(ExternalSupplier).where(
        ExternalSupplier.id == supplier_id,
        ExternalSupplier.user_id == user_id,
    )
    if lock:
        statement = statement.with_for_update()
    supplier = await session.scalar(statement)
    if not supplier or (enabled and not supplier.enabled):
        raise CardApiConfigurationError("外部货源不存在或已停用")
    return supplier


def validate_supplier_sku(config: dict[str, Any]) -> str:
    sku = config.get("supplier_sku")
    if not isinstance(sku, str) or not sku.strip() or len(sku.strip()) > 128:
        raise CardApiConfigurationError("货源 SKU 必须为 1–128 个字符")
    return sku.strip()


def _is_public_ip(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not (ip.is_multicast or ip.is_reserved)


def is_cluster_supplier_endpoint(url: URL) -> bool:
    """仅识别 Kubernetes Service 的完整集群 DNS 名称。"""
    return bool(url.host and re.fullmatch(
        r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.svc\.cluster\.local",
        url.host,
    ))


def supplier_endpoint(value: Any, *, allow_internal: bool = False) -> URL:
    try:
        url = URL(value.strip()) if isinstance(value, str) else URL()
        if (
            not url.host or url.user is not None
            or url.query_string or url.fragment or url.port == 0
        ):
            raise ValueError
        if is_cluster_supplier_endpoint(url):
            if allow_internal and url.scheme in {"http", "https"}:
                return url
            raise ValueError
        if url.scheme != "https":
            raise ValueError
        try:
            ipaddress.ip_address(url.host)
        except ValueError:
            return url
        if _is_public_ip(url.host):
            return url
    except (ValueError, UnicodeError):
        pass
    raise CardApiConfigurationError("请输入公网 HTTPS 取码地址（管理员也可使用集群 Service 地址），地址不能包含账号、查询参数或片段")


class PublicSupplierResolver(ThreadedResolver):
    """仅将已验证为公网地址的 DNS 结果交给连接器。"""

    async def resolve(self, host: str, port: int = 0, family: int = socket.AF_UNSPEC):
        results = await super().resolve(host, port, family)
        public_results = [result for result in results if _is_public_ip(result["host"])]
        if not public_results:
            raise CardApiConfigurationError("取码接口必须解析为公网地址")
        return public_results


async def _supplier_token_cipher(session) -> Fernet:
    secret = await session.scalar(select(SystemSetting.value).where(SystemSetting.key == "security.jwt_secret_key"))
    if is_weak_jwt_secret(secret):
        raise CardApiConfigurationError("系统密钥尚未初始化，请稍后重试")
    key = hmac.digest(secret.encode(), b"xianyu/supplier-token/v1", "sha256")
    return Fernet(base64.urlsafe_b64encode(key))


async def store_supplier_token(session, endpoint: URL, token: str) -> str:
    if not isinstance(token, str) or not re.fullmatch(r"[!-~]{1,2048}", token):
        raise CardApiConfigurationError("请输入有效的取码 Token")
    cipher = await _supplier_token_cipher(session)
    return cipher.encrypt(json.dumps([str(endpoint), token]).encode()).decode("ascii")


async def read_supplier_token(session, endpoint: URL, value: str) -> str:
    if not isinstance(value, str) or not value:
        raise CardApiConfigurationError("请在卡券中配置取码 Token")
    cipher = await _supplier_token_cipher(session)
    try:
        saved_endpoint, token = json.loads(cipher.decrypt(value.encode()))
    except (InvalidToken, ValueError, TypeError):
        raise CardApiConfigurationError("请重新填写取码 Token") from None
    if saved_endpoint != str(endpoint):
        raise CardApiConfigurationError("取码地址变更后需要重新填写 Token")
    return token


async def allocate_supplier_code(
    *,
    endpoint: URL,
    token: str,
    sku: str,
    account_id: str,
    order_id: str,
    unit_index: int,
) -> str:
    allocation = json.dumps(["xianyu", account_id, order_id, unit_index], separators=(",", ":"))
    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": hashlib.sha256(allocation.encode()).hexdigest(),
    }
    payload = {"sku": sku}
    resolver = ThreadedResolver() if is_cluster_supplier_endpoint(endpoint) else PublicSupplierResolver()
    try:
        connector = aiohttp.TCPConnector(resolver=resolver)
        async with aiohttp.ClientSession(connector=connector, timeout=aiohttp.ClientTimeout(total=5)) as session:
            for attempt in range(2):
                try:
                    async with session.post(endpoint, json=payload, headers=headers, allow_redirects=False) as response:
                        if response.status in (200, 201):
                            return await _read_supplier_code(response)
                        if response.status == 409:
                            raise CardApiError("供货方拒绝取码，请检查货源库存和原订单分配")
                        if response.status not in (408, 429) and response.status < 500:
                            raise CardApiError(f"外部供货取码失败（HTTP {response.status}）")
                except (aiohttp.ClientError, asyncio.TimeoutError):
                    pass
                if attempt == 0:
                    await asyncio.sleep(0.25)
    finally:
        await resolver.close()
    raise CardApiError("取码暂时失败，重试将沿用原订单的取码键")


async def _read_supplier_code(response: aiohttp.ClientResponse) -> str:
    data = await _read_supplier_data(response)
    code = data.get("code")
    if not isinstance(code, str) or not code.strip() or len(code) > 512:
        raise CardApiError("取码响应需返回 1–512 个字符的卡密")
    return code


async def _read_supplier_data(response: aiohttp.ClientResponse, max_bytes: int = 16_384) -> dict:
    try:
        body = await response.content.readexactly(max_bytes + 1)
    except asyncio.IncompleteReadError as error:
        body = error.partial
    if len(body) > max_bytes:
        raise CardApiError("货源响应超过大小限制")
    try:
        data = json.loads(body)["data"]
        if not isinstance(data, dict):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise CardApiError("货源响应格式无效") from None
    return data


async def query_supplier_stock(endpoint: URL, token: str, sku: str) -> int:
    resolver = ThreadedResolver() if is_cluster_supplier_endpoint(endpoint) else PublicSupplierResolver()
    try:
        async with aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(resolver=resolver), timeout=aiohttp.ClientTimeout(total=5),
        ) as session:
            async with session.get(
                endpoint, params={"sku": sku},
                headers={"Authorization": f"Bearer {token}"}, allow_redirects=False,
            ) as response:
                if response.status != 200:
                    raise CardApiError(f"库存查询失败（HTTP {response.status}）")
                data = await _read_supplier_data(response)
                available = data.get("available")
                if type(available) is not int or available < 0 or data.get("sku") != sku:
                    raise CardApiError("货源库存响应无效")
                return available
    except (aiohttp.ClientError, asyncio.TimeoutError) as error:
        raise CardApiError("货源连接失败或超时") from error
    finally:
        await resolver.close()


async def query_supplier_catalog(endpoint: URL, token: str) -> list[dict]:
    """使用同一取码地址列出 Token 授权的 SKU，忽略响应中的无关字段。"""
    resolver = ThreadedResolver() if is_cluster_supplier_endpoint(endpoint) else PublicSupplierResolver()
    try:
        async with aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(resolver=resolver), timeout=aiohttp.ClientTimeout(total=15),
        ) as session:
            async with session.get(endpoint, params={"catalog": "1"},
                                   headers={"Authorization": f"Bearer {token}"}, allow_redirects=False) as response:
                if response.status != 200:
                    raise CardApiError(f"查询货源目录失败（HTTP {response.status}），请确认供货方支持目录接口")
                data = await _read_supplier_data(response, max_bytes=1_048_576)
                entries = data.get("skus")
                if not isinstance(entries, list) or len(entries) > 1000:
                    raise CardApiError("货源目录格式无效或超过 1000 个 SKU")
                result = []
                seen = set()
                for entry in entries:
                    if not isinstance(entry, dict):
                        raise CardApiError("货源目录格式无效")
                    sku = validate_supplier_sku({"supplier_sku": entry.get("sku")})
                    available = entry.get("available")
                    active = entry.get("active", True)
                    if sku in seen or type(available) is not int or available < 0 or type(active) is not bool:
                        raise CardApiError("货源目录 SKU 或库存字段无效")
                    seen.add(sku)
                    safe = {key: value[:256] if isinstance(value, str) else None
                            for key in ("sku_code", "name", "product_name", "price")
                            for value in (entry.get(key),)}
                    result.append({"sku": sku, "available": available, "active": active, **safe})
                return result
    except (aiohttp.ClientError, asyncio.TimeoutError) as error:
        raise CardApiError("货源目录连接失败或超时") from error
    finally:
        await resolver.close()
