from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol


class WorkPartNormalizationRepository(Protocol):
    """
    Порт нормализации работ и запчастей core-заказа.
    """

    def get_order(self, order_id: int) -> dict[str, Any] | None:
        ...

    def get_order_by_booking_id(self, booking_id: int) -> dict[str, Any] | None:
        ...

    def count_works(self, order_id: int) -> int:
        ...

    def count_parts(self, order_id: int) -> int:
        ...

    def lookup_work(self, name: str) -> dict[str, Any] | None:
        ...

    def lookup_part(self, name: str) -> dict[str, Any] | None:
        ...

    def replace_works(
        self,
        order_id: int,
        rows: list[dict[str, Any]],
        now: datetime,
    ) -> int:
        ...

    def replace_parts(
        self,
        order_id: int,
        rows: list[dict[str, Any]],
        now: datetime,
    ) -> int:
        ...

    def recalc_totals(self, order_id: int, now: datetime) -> bool:
        ...

    def list_candidate_order_ids(
        self,
        limit: int = 1000,
        force: bool = False,
    ) -> list[int]:
        ...

    def list_order_ids_with_normalized(
        self,
        limit: int = 100000,
    ) -> list[int]:
        ...

    def status(self) -> dict[str, int]:
        ...