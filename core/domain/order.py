from __future__ import annotations

from enum import Enum
from typing import Union


class OrderStatus(str, Enum):
    """
    Статусы заказа-наряда.

    Соответствие старой системе:
    - draft       -> черновик, если понадобится;
    - confirmed   -> запись подтверждена клиентом/системой;
    - approved    -> менеджер принял в работу;
    - in_progress -> работа начата;
    - completed   -> работа завершена;
    - cancelled   -> отменено.
    """
    DRAFT = "draft"
    CONFIRMED = "confirmed"
    APPROVED = "approved"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


StatusLike = Union[str, OrderStatus]


# ============================================================================
# Разрешённые переходы статусов
# ============================================================================

ALLOWED_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.DRAFT: {
        OrderStatus.CONFIRMED,
        OrderStatus.CANCELLED,
    },
    OrderStatus.CONFIRMED: {
        OrderStatus.APPROVED,
        OrderStatus.IN_PROGRESS,
        OrderStatus.CANCELLED,
    },
    OrderStatus.APPROVED: {
        OrderStatus.IN_PROGRESS,
        OrderStatus.CANCELLED,
    },
    OrderStatus.IN_PROGRESS: {
        OrderStatus.COMPLETED,
        OrderStatus.CANCELLED,
    },
    OrderStatus.COMPLETED: set(),
    OrderStatus.CANCELLED: set(),
}


def normalize_status(value: StatusLike | None) -> OrderStatus | None:
    """
    Приводит строку или enum к OrderStatus.
    Возвращает None, если статус неизвестен.
    """
    if value is None:
        return None

    if isinstance(value, OrderStatus):
        return value

    try:
        return OrderStatus(str(value).strip().lower())
    except ValueError:
        return None


def can_transition(from_status: StatusLike, to_status: StatusLike) -> bool:
    """
    Проверяет, разрешён ли переход из одного статуса в другой.
    """
    f = normalize_status(from_status)
    t = normalize_status(to_status)

    if f is None or t is None:
        return False

    return t in ALLOWED_TRANSITIONS.get(f, set())


def is_terminal(status: StatusLike) -> bool:
    """
    Терминальные статусы: заказ больше нельзя менять штатными операциями.
    """
    s = normalize_status(status)
    return s in {OrderStatus.COMPLETED, OrderStatus.CANCELLED}