"""Пакет middlewares — промежуточные слои.

Применяются ДО вызова обработчиков:
 - role_check: проверка, что у пользователя есть права
 - rate_limit: защита от спама (не чаще 1 действия в 0.5 сек)

Используются в router.py.
"""
from middlewares.role_check import (
    require_owner, require_manager, require_master,
    require_manager_or_owner, require_master_or_manager,
    AccessDeniedError,
)
from middlewares.rate_limit import (
    check_rate_limit, RateLimitError, reset_rate_limit,
)

__all__ = [
    "require_owner", "require_manager", "require_master",
    "require_manager_or_owner", "require_master_or_manager",
    "AccessDeniedError",
    "check_rate_limit", "RateLimitError", "reset_rate_limit",
]
