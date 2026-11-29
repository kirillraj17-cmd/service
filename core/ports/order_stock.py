from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol


class OrderStockRepository(Protocol):
    """
    Порт интеграции core-заказов и склада.

    Используется OrderStockIntegrationService для:
    - чтения заказа;
    - чтения нормализованных запчастей заказа;
    - чтения активных резервов;
    - обновления статусов строк core_order_parts;
    - записи доменных событий и аудита.
    """

    def get_order(self, order_id: int) -> dict[str, Any] | None:
        ...

    def get_order_by_booking_id(self, booking_id: int) -> dict[str, Any] | None:
        ...

    def list_order_parts(self, order_id: int) -> list[dict[str, Any]]:
        ...

    def get_active_reserved_qty(self, order_id: int, article: str) -> float:
        ...

    def list_active_reservations(self, order_id: int) -> list[dict[str, Any]]:
        ...

    def update_part_reserved(self, part_id: int, now: datetime) -> None:
        ...

    def update_part_installed(self, part_id: int, now: datetime) -> None:
        ...

    def update_part_cancelled(self, part_id: int, now: datetime) -> None:
        ...

    def write_event(
        self,
        order_id: int,
        event_type: str,
        payload: dict[str, Any],
        actor_type: str,
        actor_id: int | None,
        channel: str | None,
        now: datetime,
    ) -> None:
        ...

    def write_audit(
        self,
        order_id: int,
        action: str,
        details: dict[str, Any],
        actor_type: str,
        actor_id: int | None,
        channel: str | None,
        now: datetime,
    ) -> None:
        ...

    def list_candidate_order_ids(
        self,
        limit: int = 1000,
    ) -> list[int]:
        ...

    def status_counts(self) -> dict[str, int]:
        ...