"""Проверка ролей.

ВАЖНО: владелец автоматически имеет права менеджера и мастера.
"""
import logging
from db import managers as managers_repo
from db import masters as masters_repo

logger = logging.getLogger(__name__)


class AccessDeniedError(Exception):
    """У пользователя нет прав на это действие."""
    pass


def require_owner(user_id: int) -> None:
    if not managers_repo.is_owner(user_id):
        logger.warning(f"Access denied: user {user_id} is not owner")
        raise AccessDeniedError("Только для владельца")


def require_manager(user_id: int) -> None:
    """Менеджер ИЛИ владелец."""
    if not (managers_repo.is_manager(user_id) or managers_repo.is_owner(user_id)):
        logger.warning(f"Access denied: user {user_id} is not manager/owner")
        raise AccessDeniedError("Только для менеджера")


def require_master(user_id: int) -> None:
    """Мастер ИЛИ владелец."""
    if not (masters_repo.is_master(user_id) or managers_repo.is_owner(user_id)):
        logger.warning(f"Access denied: user {user_id} is not master/owner")
        raise AccessDeniedError("Только для мастера")


def require_manager_or_owner(user_id: int) -> None:
    require_manager(user_id)


def require_master_or_manager(user_id: int) -> None:
    if not (masters_repo.is_master(user_id)
            or managers_repo.is_manager(user_id)
            or managers_repo.is_owner(user_id)):
        raise AccessDeniedError("Только для мастера или менеджера")


def is_owner(user_id: int) -> bool:
    try:
        return managers_repo.is_owner(user_id)
    except Exception:
        return False


def is_manager(user_id: int) -> bool:
    try:
        return managers_repo.is_manager(user_id) or managers_repo.is_owner(user_id)
    except Exception:
        return False


def is_master(user_id: int) -> bool:
    try:
        return masters_repo.is_master(user_id) or managers_repo.is_owner(user_id)
    except Exception:
        return False