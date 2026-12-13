"""数据库公共筛选条件。"""
from __future__ import annotations

from typing import Any

from sqlalchemy import Boolean


def deletion_state(model: Any, is_deleted: bool):
    """按模型或别名的列类型筛选布尔或 0/1 软删除字段。"""
    column = model.is_deleted
    state = is_deleted if isinstance(column.type, Boolean) else int(is_deleted)
    return column == state


def not_deleted(model: Any):
    """返回未删除条件；参数为模型或别名，不包含权限筛选，也不将NULL当作未删除。"""
    return deletion_state(model, False)
