from __future__ import annotations

from typing import Any

from core.ports.core_order_read import CoreOrderReadRepository


class CoreOrderQueries:
    """
    Читающий сервис для core-заказов.

    Используется веб-интерфейсом, CLI и будущими отчетами.
    """

    def __init__(self, repository: CoreOrderReadRepository) -> None:
        self.repo = repository

    def list_orders(
        self,
        *,
        status: str | None = None,
        search: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        page: int = 1,
        per_page: int = 25,
    ) -> dict[str, Any]:
        return self.repo.list_orders(
            status=status,
            search=search,
            date_from=date_from,
            date_to=date_to,
            page=page,
            per_page=per_page,
        )

    def get_order_detail(self, order_id: int) -> dict[str, Any] | None:
        order = self.repo.get_order(order_id)
        if not order:
            return None

        order["status_history"] = self.repo.get_status_history(order_id)
        order["events"] = self.repo.get_events(order_id)
        order["audit"] = self.repo.get_audit(order_id)
        order["normalized_works"] = self.repo.get_order_works(order_id)
        order["normalized_parts"] = self.repo.get_order_parts(order_id)

        return order

    def status_counts(self) -> dict[str, int]:
        return self.repo.counts_by_status()