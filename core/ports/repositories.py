from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol


class OrderRepository(Protocol):
    """
    Порт хранилища заказов.

    Реализация может быть SQLite, PostgreSQL, in-memory для тестов.
    """

    def generate_order_number(self, now: datetime) -> str:
        ...

    def create_order(
        self,
        fields: dict[str, Any],
        event_payload: dict[str, Any],
        actor_type: str,
        actor_id: int | None,
        channel: str | None,
        now: datetime,
    ) -> int:
        ...

    def get_order(self, order_id: int) -> dict[str, Any] | None:
        ...

    def get_order_by_booking_id(self, booking_id: int) -> dict[str, Any] | None:
        ...

    def transition_order(
        self,
        *,
        order_id: int,
        from_status: str,
        to_status: str,
        actor_type: str,
        actor_id: int | None,
        actor_name: str | None,
        channel: str | None,
        comment: str | None,
        event_type: str,
        event_payload: dict[str, Any],
        audit_action: str,
        audit_details: dict[str, Any],
        now: datetime,
    ) -> dict[str, Any] | None:
        ...