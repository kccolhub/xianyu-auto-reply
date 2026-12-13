"""从闲鱼卖家数据罗盘获取数据总览和流量分布。"""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

import aiohttp
from loguru import logger

from common.services.xianyu_mtop import VALIDATE_MARKERS
from common.services.xianyu_seller_item_client import SELLER_BIZ_HEADERS, SELLER_REFERER
from common.utils.cookie_refresh import (
    handle_token_expired_response,
    is_session_expired_error,
    is_token_expired_error,
)
from common.utils.xianyu_utils import generate_sign, trans_cookies

SELLER_SUMMARY_API = "mtop.alibaba.idle.seller.pc.datacompass.singleuser.seller.summary"
BROWSE_SUMMARY_API = "mtop.alibaba.idle.seller.pc.datacompass.singleuser.browse.summary"
MAX_ATTEMPTS = 3


async def fetch_seller_summary(
    cookies_str: str,
    date_type: str = "recent7d",
    date_range: str = "",
) -> dict[str, Any]:
    return await _fetch_datacompass(SELLER_SUMMARY_API, cookies_str, {
        "dateRange": date_range,
        "dateType": date_type,
        "ms": "",
        "selectedSellerId": "undefined",
    })


async def fetch_browse_summary(
    cookies_str: str,
    date_type: str = "recent7d",
    date_range: str = "",
) -> dict[str, Any]:
    data = {"dateType": date_type}
    if date_type == "customDate" and date_range:
        data["dateRange"] = date_range
    return await _fetch_datacompass(BROWSE_SUMMARY_API, cookies_str, data)


def _failure(message: str) -> dict[str, Any]:
    return {"success": False, "message": message}


def _business_error(ret: list[str], data: Any) -> str | None:
    text = " ".join(ret)
    if isinstance(data, dict):
        text += f" {data.get('code') or ''} {data.get('msg') or ''}"
    if is_session_expired_error([text]) or is_token_expired_error([text]):
        return "闲鱼账号登录已过期，请在账号管理重新登录"
    if any(marker in text for marker in VALIDATE_MARKERS):
        return "闲鱼要求验证账号，请在闲鱼完成验证后重试"
    if any(marker in text for marker in (
        "PERMISSION_EXCEPTION", "FAIL_BIZ_IDLE_USER_UNAUTHORIZED", "无权限访问",
    )):
        return "该账号暂无卖家数据罗盘权限，请在闲鱼鱼小铺工作台核对"
    return None


async def _fetch_datacompass(
    api: str, cookies_str: str, data: dict[str, str],
) -> dict[str, Any]:
    if not cookies_str:
        return _failure("闲鱼账号尚未登录，请先登录")

    url = f"https://h5api.m.goofish.com/h5/{api}/1.0/"
    data_val = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    timeout = aiohttp.ClientTimeout(total=12)
    async with aiohttp.ClientSession(timeout=timeout, cookie_jar=aiohttp.DummyCookieJar()) as session:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if attempt > 1:
                await asyncio.sleep(attempt - 1)
            try:
                cookies = trans_cookies(cookies_str)
            except (ValueError, TypeError):
                return _failure("闲鱼登录信息格式异常，请在账号管理重新登录")
            token = cookies.get("_m_h5_tk", "").split("_")[0]
            timestamp = str(int(time.time() * 1000))
            params = {
                "jsv": "2.7.2",
                "appKey": "34839810",
                "t": timestamp,
                "sign": generate_sign(timestamp, token, data_val),
                "v": "1.0",
                "type": "originaljson",
                "accountSite": "xianyu",
                "dataType": "json",
                "timeout": "20000",
                "showErrorToast": "true",
                "api": api,
                "sessionOption": "AutoLoginOnly",
            }
            headers = {
                "accept": "application/json",
                "content-type": "application/x-www-form-urlencoded",
                "cookie": cookies_str,
                "Referer": SELLER_REFERER,
                **SELLER_BIZ_HEADERS,
                "user-agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/146.0.0.0 Safari/537.36"
                ),
            }

            try:
                async with session.post(url, params=params, data={"data": data_val}, headers=headers) as response:
                    if response.status >= 500 or response.status == 408:
                        logger.warning("卖家数据罗盘 {} 请求失败，HTTP {}，第 {} 次", api, response.status, attempt)
                        continue
                    if response.status == 429:
                        return _failure("闲鱼数据罗盘请求频繁，请稍后重试")
                    if response.status == 401:
                        return _failure("闲鱼账号登录已过期，请在账号管理重新登录")
                    if response.status == 403:
                        return _failure("闲鱼拒绝访问卖家数据罗盘，请检查闲鱼登录状态和账号权限")
                    if response.status != 200:
                        logger.warning("卖家数据罗盘 {} 返回 HTTP {}", api, response.status)
                        return _failure("闲鱼数据罗盘暂时无法访问，请稍后重试")

                    result = await response.json(content_type=None)
                    if not isinstance(result, dict):
                        return _failure("闲鱼数据罗盘返回的数据格式异常")
                    ret = result.get("ret") or []
                    if not isinstance(ret, list):
                        ret = [ret]
                    ret = [entry for entry in ret if isinstance(entry, str)]
                    if is_token_expired_error(ret) and attempt < MAX_ATTEMPTS:
                        refreshed, new_cookies = handle_token_expired_response(response, cookies_str)
                        if refreshed and new_cookies != cookies_str:
                            cookies_str = new_cookies
                            continue

                    payload = result.get("data")
                    error = _business_error(ret, payload)
                    if not error and any(entry == "SUCCESS" or entry.startswith("SUCCESS::") for entry in ret):
                        if payload is None:
                            payload = {}
                        if isinstance(payload, dict):
                            return {"success": True, "message": "获取成功", "data": payload}
                        return _failure("闲鱼数据罗盘返回的数据格式异常")

                    raw_code = ret[0].partition("::")[0] if ret else ""
                    code = raw_code if re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", raw_code) else "unknown"
                    logger.warning("卖家数据罗盘 {} 返回业务错误 {}", api, code)
                    return _failure(error or "闲鱼数据罗盘未能提供数据，请稍后重试")
            except (json.JSONDecodeError, UnicodeError):
                logger.warning("卖家数据罗盘 {} 返回非 JSON 响应", api)
                return _failure("闲鱼数据罗盘返回的数据格式异常")
            except (aiohttp.ClientError, TimeoutError) as exc:
                logger.warning("卖家数据罗盘 {} 请求失败，第 {} 次，{}", api, attempt, type(exc).__name__)

    return _failure("暂时连不上闲鱼数据罗盘，请稍后重试")
