from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class MovementType:
    """
    Типы складских движений.

    Quantity в movement всегда положительное.
    Знак эффекта на остаток определяется типом.
    """

    INITIAL = "initial"
    PURCHASE_IN = "purchase_in"

    RESERVE = "reserve"
    UNRESERVE = "unreserve"

    CONSUME = "consume"

    RETURN_FROM_CLIENT = "return_from_client"
    RETURN_TO_SUPPLIER = "return_to_supplier"

    WRITE_OFF = "write_off"

    INVENTORY_GAIN = "inventory_gain"
    INVENTORY_LOSS = "inventory_loss"

    TRANSFER = "transfer"


class ReservationStatus:
    RESERVED = "reserved"
    CONSUMED = "consumed"
    RELEASED = "released"
    EXPIRED = "expired"


# ============================================================================
# Эффект движения на количественный остаток на складе.
#
# +1  -> увеличивает qty_on_hand
# -1  -> уменьшает qty_on_hand
#  0  -> не влияет на qty_on_hand, только на резервы/аудит
# ============================================================================

ON_HAND_EFFECT: dict[str, int] = {
    MovementType.INITIAL: 1,
    MovementType.PURCHASE_IN: 1,
    MovementType.RETURN_FROM_CLIENT: 1,
    MovementType.INVENTORY_GAIN: 1,

    MovementType.CONSUME: -1,
    MovementType.WRITE_OFF: -1,
    MovementType.INVENTORY_LOSS: -1,
    MovementType.RETURN_TO_SUPPLIER: -1,

    MovementType.RESERVE: 0,
    MovementType.UNRESERVE: 0,
    MovementType.TRANSFER: 0,
}

POSITIVE_ON_HAND_TYPES: tuple[str, ...] = tuple(
    key for key, value in ON_HAND_EFFECT.items() if value > 0
)

NEGATIVE_ON_HAND_TYPES: tuple[str, ...] = tuple(
    key for key, value in ON_HAND_EFFECT.items() if value < 0
)

NEUTRAL_ON_HAND_TYPES: tuple[str, ...] = tuple(
    key for key, value in ON_HAND_EFFECT.items() if value == 0
)


@dataclass(frozen=True)
class StockArticle:
    """
    Простая структура для нормализованной запчасти.
    """
    article: str
    name: str = ""
    quantity: float = 0.0
    unit_cost: float = 0.0
    unit_price: float = 0.0
    category: str | None = None
    model: str | None = None


def normalize_article(value: Any) -> str:
    """
    Нормализует артикул/код запчасти.

    Важно:
    - не приводит к upper/lower, чтобы не ломать реальные артикулы;
    - убирает крайние пробелы;
    - схлопывает внутренние повторяющиеся пробелы.
    """
    import re

    text = str(value or "").strip()
    if not text:
        return ""

    return re.sub(r"\s+", " ", text)


def is_positive_quantity(value: Any) -> bool:
    try:
        return float(value) > 0
    except (TypeError, ValueError):
        return False


def is_non_negative_quantity(value: Any) -> bool:
    try:
        return float(value) >= 0
    except (TypeError, ValueError):
        return False


def quantities_equal(a: float, b: float, eps: float = 1e-6) -> bool:
    return abs(float(a) - float(b)) <= eps