"""外部供货的无需邮寄凭证。聊天备注和凭证分别基于原始卡密生成。"""
import re
from collections.abc import Mapping, Sequence

from common.services.card_api import CardApiConfigurationError


_VARIABLE = re.compile(r"\{([a-zA-Z_]+)\}")
_CONTEXT = {"order_id", "item_id", "item_title", "buyer_name", "buyer_id", "seller_name"}
_SUPPORTED = _CONTEXT | {"supplier_sku", "quantity", "DELIVERY_CONTENT", "MASKED_DELIVERY_CONTENT"}


def proof_template(config: Mapping) -> str:
    value = config.get("shipping_proof_template", "")
    if not isinstance(value, str):
        raise CardApiConfigurationError("发货凭证模板应为文本")
    remaining = _VARIABLE.sub("", value)
    if "{" in remaining or "}" in remaining or set(_VARIABLE.findall(value)) - _SUPPORTED:
        raise CardApiConfigurationError("发货凭证模板包含未知或不完整的变量，请使用下方列出的占位符")
    return value.strip()


def render_supplier_proof(template: str, context: Mapping, sku: str, codes: Sequence[str]) -> str:
    """一单一份，变量仅展开一次，避免二次解析昵称或卡密中的占位符。"""
    values = {name: str(context.get(name) or "") for name in _CONTEXT}
    values.update(supplier_sku=sku, quantity=str(len(codes)))
    if "{DELIVERY_CONTENT}" in template:
        values["DELIVERY_CONTENT"] = "\n".join(codes)
    if "{MASKED_DELIVERY_CONTENT}" in template:
        values["MASKED_DELIVERY_CONTENT"] = "\n".join(
            "****" + (code[-4:] if len(code) > 4 else "") for code in codes
        )
    return _VARIABLE.sub(lambda match: values[match[1]], template).strip()
