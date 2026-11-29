from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

# ============================================================================
# Типы доменных событий заказа
# ============================================================================

ORDER_CREATED = "order.created"
ORDER_CONFIRMED = "order.confirmed"
ORDER_APPROVED = "order.approved"
ORDER_STARTED = "order.started"
ORDER_COMPLETED = "order.completed"
ORDER_CANCELLED = "order.cancelled"

# ============================================================================
# Типы доменных событий склада
# ============================================================================

STOCK_PURCHASE_RECEIVED = "stock.purchase_received"
STOCK_RESERVED = "stock.reserved"
STOCK_UNRESERVED = "stock.unreserved"
STOCK_CONSUMED = "stock.consumed"
STOCK_WRITTEN_OFF = "stock.written_off"
STOCK_INVENTORY_GAIN = "stock.inventory_gain"
STOCK_INVENTORY_LOSS = "stock.inventory_loss"

# ============================================================================
# Типы доменных событий финансов
# ============================================================================

PAYMENT_RECEIVED = "payment.received"
PAYMENT_REFUNDED = "payment.refunded"
EXPENSE_CREATED = "expense.created"

# ============================================================================
# Типы доменных событий CRM
# ============================================================================

LEAD_CREATED = "lead.created"
LEAD_CONVERTED = "lead.converted"
TASK_CREATED = "task.created"
TASK_COMPLETED = "task.completed"


@dataclass
class DomainEvent:
    """
    Доменное событие.

    Это не транспортное сообщение и не уведомление.
    Это факт: в системе что-то произошло.

    Например:
    - заказ создан;
    - заказ переведён в работу;
    - оплата получена;
    - деталь списана со склада.
    """
    event_type: str
    aggregate_type: str
    aggregate_id: int | None

    payload: dict[str, Any] = field(default_factory=dict)

    actor_type: str | None = None
    actor_id: int | None = None
    channel: str | None = None

    occurred_at: datetime | None = None