from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol


class PaymentRepository(Protocol):
    """Порт финансового контура core-заказа (оплаты/возвраты)."""

    def get_order(self, order_id: int) -> dict[str, Any] | None: ...

    def list_payments(self, order_id: int) -> list[dict[str, Any]]: ...

    def list_all_payments(
        self,
        *,
        order_id: int | None = None,
        direction: str | None = None,
        status: str | None = None,
        method: str | None = None,
        page: int = 1,
        per_page: int = 50,
    ) -> dict[str, Any]: ...

    def get_payment(self, payment_id: int) -> dict[str, Any] | None: ...

    def create_payment(
        self,
        *,
        order_id: int,
        direction: str,
        amount: float,
        status: str,
        currency: str,
        method: str | None,
        paid_at: str | None,
        comment: str | None,
        legacy_ref: str | None,
        actor_type: str,
        actor_id: int | None,
        actor_name: str | None,
        channel: str | None,
        now: datetime,
    ) -> int: ...

    def void_payment(self, payment_id: int, now: datetime) -> bool: ...

    def sum_paid(self, order_id: int) -> float: ...

    def recalc_order_paid(self, order_id: int, now: datetime) -> dict[str, Any]: ...

    def has_any_payments(self, order_id: int) -> bool: ...

    def migrate_legacy_paid(
        self,
        *,
        dry_run: bool,
        actor_type: str,
        actor_id: int | None,
        channel: str,
        now: datetime,
    ) -> dict[str, Any]: ...

    def status_counts(self) -> dict[str, int]: ...