from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.domain.order import OrderStatus


@dataclass
class CreateOrderCommand:
    """
    Команда создания заказа.

    В пакете 2 она делается универсальной, чтобы позже можно было:
    - создавать заказ из старой booking;
    - создавать заказ из лида;
    - создавать заказ вручную из веба;
    - создавать заказ из бота.
    """
    booking_id: int | None = None
    lead_id: int | None = None
    client_id: int | None = None
    vehicle_id: int | None = None

    service_type: str | None = None
    scheduled_at: str | None = None

    status: str = OrderStatus.DRAFT.value

    master_id: int | None = None
    manager_id: int | None = None

    mileage: int | None = None
    work_done_text: str | None = None
    parts_used_text: str | None = None
    manager_comment: str | None = None
    notes: str | None = None

    total_amount: float = 0.0
    paid_amount: float = 0.0
    currency: str = "RUB"

    actor_type: str = "system"
    actor_id: int | None = None
    actor_name: str | None = None
    channel: str | None = None

    idempotency_key: str | None = None


@dataclass
class OrderActionCommand:
    """
    Базовая команда действия над заказом.
    """
    order_id: int

    actor_type: str = "system"
    actor_id: int | None = None
    actor_name: str | None = None
    channel: str | None = None

    comment: str | None = None
    idempotency_key: str | None = None


@dataclass
class ConfirmOrderCommand(OrderActionCommand):
    """
    Подтвердить заказ.

    В текущей бизнес-логике это означает перевод:
    confirmed -> approved
    """
    pass


@dataclass
class StartOrderCommand(OrderActionCommand):
    """
    Начать работу.

    approved/confirmed -> in_progress
    """
    pass


@dataclass
class CompleteOrderCommand(OrderActionCommand):
    """
    Завершить работу.

    in_progress -> completed
    """
    pass


@dataclass
class CancelOrderCommand(OrderActionCommand):
    """
    Отменить заказ.

    Разрешено из большинства активных статусов, кроме completed.
    """
    pass