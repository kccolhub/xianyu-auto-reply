"""管理当前用户的外部货源连接及凭证。"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from common.models.external_supplier import ExternalSupplier
from common.models.user import User
from common.services.card_api import CardApiConfigurationError, CardApiError
from common.services.supplier_fulfillment import query_supplier_catalog, query_supplier_stock, read_supplier_token, require_supplier, store_supplier_token, supplier_endpoint
from common.utils.auth_scope import is_admin_user

router = APIRouter(prefix="/external-suppliers", tags=["外部货源"])


class SupplierInput(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    endpoint: str = Field(min_length=1, max_length=2048)
    token: SecretStr | None = None
    enabled: bool = True


class SupplierView(BaseModel):
    id: int
    name: str
    endpoint: str
    enabled: bool
    token_configured: bool


def _view(supplier: ExternalSupplier) -> SupplierView:
    return SupplierView(
        id=supplier.id, name=supplier.name, endpoint=supplier.endpoint,
        enabled=supplier.enabled, token_configured=bool(supplier.token_ciphertext),
    )


async def _save(session: AsyncSession, supplier: ExternalSupplier, request: SupplierInput, *, allow_internal: bool) -> SupplierView:
    name = request.name.strip()
    if not name:
        raise HTTPException(400, "请输入货源名称")
    try:
        endpoint = supplier_endpoint(request.endpoint, allow_internal=allow_internal)
        token = request.token.get_secret_value().strip() if request.token else ""
        if token:
            supplier.token_ciphertext = await store_supplier_token(session, endpoint, token)
        elif supplier.endpoint != str(endpoint) or not supplier.token_ciphertext:
            raise CardApiConfigurationError("新建货源或更换地址时，请填写取码 Token")
    except CardApiConfigurationError as error:
        raise HTTPException(400, str(error)) from error
    supplier.name = name
    supplier.endpoint = str(endpoint)
    supplier.enabled = request.enabled
    session.add(supplier)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "货源名称已存在") from None
    await session.refresh(supplier)
    return _view(supplier)


@router.get("", response_model=list[SupplierView])
async def list_suppliers(
    user: User = Depends(deps.get_current_active_user),
    session: AsyncSession = Depends(deps.get_db_session),
):
    suppliers = (await session.scalars(select(ExternalSupplier).where(
        ExternalSupplier.user_id == user.id,
    ).order_by(ExternalSupplier.id))).all()
    return [_view(supplier) for supplier in suppliers]


@router.post("", response_model=SupplierView, status_code=201)
async def create_supplier(
    request: SupplierInput,
    user: User = Depends(deps.get_current_active_user),
    session: AsyncSession = Depends(deps.get_db_session),
):
    return await _save(session, ExternalSupplier(user_id=user.id), request, allow_internal=is_admin_user(user))


@router.put("/{supplier_id}", response_model=SupplierView)
async def update_supplier(
    supplier_id: int,
    request: SupplierInput,
    user: User = Depends(deps.get_current_active_user),
    session: AsyncSession = Depends(deps.get_db_session),
):
    try:
        supplier = await require_supplier(session, user.id, supplier_id, enabled=False, lock=True)
    except CardApiConfigurationError as error:
        raise HTTPException(404, str(error)) from error
    return await _save(session, supplier, request, allow_internal=is_admin_user(user))


@router.get("/{supplier_id}/stock")
async def get_supplier_stock(
    supplier_id: int,
    sku: str = Query(min_length=1, max_length=128),
    user: User = Depends(deps.get_current_active_user),
    session: AsyncSession = Depends(deps.get_db_session),
):
    try:
        supplier = await require_supplier(session, user.id, supplier_id)
        endpoint = supplier_endpoint(supplier.endpoint, allow_internal=is_admin_user(user))
        token = await read_supplier_token(session, endpoint, supplier.token_ciphertext)
    except CardApiConfigurationError as error:
        raise HTTPException(400, str(error)) from error
    await session.rollback()  # 释放数据库连接后调用外部接口。
    try:
        available = await query_supplier_stock(endpoint, token, sku)
    except CardApiError as error:
        raise HTTPException(502, str(error)) from error
    return {"sku": sku, "available": available}


@router.get("/{supplier_id}/catalog")
async def get_supplier_catalog(
    supplier_id: int,
    user: User = Depends(deps.get_current_active_user),
    session: AsyncSession = Depends(deps.get_db_session),
):
    try:
        supplier = await require_supplier(session, user.id, supplier_id)
        endpoint = supplier_endpoint(supplier.endpoint, allow_internal=is_admin_user(user))
        token = await read_supplier_token(session, endpoint, supplier.token_ciphertext)
    except CardApiConfigurationError as error:
        raise HTTPException(400, str(error)) from error
    await session.rollback()
    try:
        return {"skus": await query_supplier_catalog(endpoint, token)}
    except CardApiError as error:
        raise HTTPException(502, str(error)) from error
