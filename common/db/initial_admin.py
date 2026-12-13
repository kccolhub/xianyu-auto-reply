"""One-time administrator setup state in the application database."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from common.db.idempotent_insert import insert_defaults
from common.models.system_setting import SystemSetting
from common.models.user import User, UserRole, UserStatus
from common.utils.security import get_password_hash

INITIAL_ADMIN_SETUP_KEY = "security.initial_admin_setup_state"
_PENDING = "pending"
_COMPLETE = "complete"


async def prepare_initial_admin_setup(connection: AsyncConnection) -> None:
    existing_user = await connection.scalar(select(User.id).limit(1))
    await insert_defaults(connection, SystemSetting.__table__, {
        "key": INITIAL_ADMIN_SETUP_KEY,
        "value": _COMPLETE if existing_user is not None else _PENDING,
        "description": "初次管理员设置状态",
    }, ("key",))


async def initial_admin_setup_pending(session: AsyncSession) -> bool:
    state = await session.scalar(
        select(SystemSetting.value).where(SystemSetting.key == INITIAL_ADMIN_SETUP_KEY)
    )
    return state == _PENDING


async def create_initial_admin(session: AsyncSession, password: str) -> bool:
    async with session.begin():
        state = await session.get(SystemSetting, INITIAL_ADMIN_SETUP_KEY, with_for_update=True)
        if state is None or state.value != _PENDING:
            return False
        if await session.scalar(select(User.id).limit(1)) is not None:
            state.value = _COMPLETE
            return False
        session.add(User(
            username="admin",
            email="admin@example.com",
            password_hash=get_password_hash(password),
            status=UserStatus.ACTIVE,
            role=UserRole.ADMIN,
        ))
        state.value = _COMPLETE
    return True
