from __future__ import annotations

from typing import Any, Protocol


class CoreOrderReadRepository(Protocol):
    """
    Порт чтения core-заказов.

    Этот порт не изменяет данные.
    Он только возвращает projections для веб-интерфейса, отчетов и CLI.
    """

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
        ...

    def get_order(self, order_id: int) -> dict[str, Any] | None:
        ...

    def get_status_history(
        self,
        order_id: int,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        ...

    def get_events(
        self,
        order_id: int,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        ...

    def get_audit(
        self,
        order_id: int,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        ...

    def get_order_works(self, order_id: int) -> list[dict[str, Any]]:
        ...

    def get_order_parts(self, order_id: int) -> list[dict[str, Any]]:
        ...

    def counts_by_status(self) -> dict[str, int]:
        ...