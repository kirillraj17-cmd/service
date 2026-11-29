from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol


class LegacySyncRepository(Protocol):
    """
    Порт для переноса старых bookings в новые core_orders.

    Реализация:
    - SQLite.
    """

    def legacy_bookings_table_exists(self) -> bool:
        ...

    def get_missing_bookings(self, limit: int = 500) -> list[dict[str, Any]]:
        ...

    def count_legacy_bookings(self) -> int | None:
        ...

    def count_core_orders(self) -> int:
        ...

    def count_missing_bookings(self) -> int:
        ...

    def create_core_order_from_booking(
        self,
        booking: dict[str, Any],
        now: datetime,
    ) -> int | None:
        ...