from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol


class StockRepository(Protocol):
    """
    Порт складского хранилища.

    Реализация:
    - SQLite.
    """

    def ensure_default_warehouse(self) -> int:
        ...

    def get_balance(self, warehouse_id: int, article: str) -> dict[str, Any] | None:
        ...

    def ensure_balance(
        self,
        warehouse_id: int,
        article: str,
        part_name: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        ...

    def get_on_hand(self, warehouse_id: int, article: str) -> float:
        ...

    def has_any_movements(self, warehouse_id: int, article: str) -> bool:
        ...

    def articles_with_movements(
        self,
        warehouse_id: int,
        articles: list[str],
    ) -> set[str]:
        ...

    def bulk_get_on_hand(
        self,
        warehouse_id: int,
        articles: list[str],
    ) -> dict[str, float]:
        ...

    def bulk_ensure_balances(
        self,
        warehouse_id: int,
        rows: list[tuple[str, str | None]],
        now: datetime,
    ) -> int:
        ...

    def list_balances(
        self,
        *,
        warehouse_id: int | None = None,
        search: str | None = None,
        threshold: float | None = None,
        page: int = 1,
        per_page: int = 50,
    ) -> dict[str, Any]:
        ...

    def list_movements(
        self,
        *,
        warehouse_id: int | None = None,
        article: str | None = None,
        order_id: int | None = None,
        movement_type: str | None = None,
        page: int = 1,
        per_page: int = 50,
    ) -> dict[str, Any]:
        ...

    def rebuild_balances(self, now: datetime) -> int:
        ...

    def status_counts(self) -> dict[str, int]:
        ...

    def legacy_parts_table_exists(self) -> bool:
        ...

    def list_used_articles_from_core_orders(
        self,
        limit: int | None = None,
    ) -> list[str]:
        ...

    def fetch_legacy_parts(
        self,
        limit: int | None = None,
        include_zero: bool = True,
        min_stock: float = 0.0,
        articles: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        ...

    def initial_stock(
        self,
        *,
        warehouse_id: int,
        article: str,
        part_name: str | None,
        quantity: float,
        unit_cost: float,
        unit_price: float,
        now: datetime,
        actor_type: str,
        actor_id: int | None,
        reason: str | None,
        comment: str | None,
    ) -> dict[str, Any]:
        ...

    def receive_stock(
        self,
        *,
        warehouse_id: int,
        article: str,
        part_name: str | None,
        quantity: float,
        unit_cost: float,
        unit_price: float,
        supplier_id: int | None,
        purchase_id: int | None,
        now: datetime,
        actor_type: str,
        actor_id: int | None,
        reason: str | None,
        comment: str | None,
    ) -> dict[str, Any]:
        ...

    def reserve_stock(
        self,
        *,
        warehouse_id: int,
        order_id: int,
        article: str,
        part_name: str | None,
        quantity: float,
        unit_cost: float,
        unit_price: float,
        now: datetime,
        actor_type: str,
        actor_id: int | None,
        comment: str | None,
    ) -> dict[str, Any]:
        ...

    def unreserve_stock(
        self,
        *,
        warehouse_id: int,
        order_id: int,
        article: str,
        quantity: float,
        now: datetime,
        actor_type: str,
        actor_id: int | None,
        comment: str | None,
    ) -> dict[str, Any]:
        ...

    def consume_stock(
        self,
        *,
        warehouse_id: int,
        order_id: int | None,
        article: str,
        part_name: str | None,
        quantity: float,
        unit_cost: float,
        unit_price: float,
        now: datetime,
        actor_type: str,
        actor_id: int | None,
        comment: str | None,
    ) -> dict[str, Any]:
        ...

    def return_from_client_stock(
        self,
        *,
        warehouse_id: int,
        order_id: int | None,
        article: str,
        part_name: str | None,
        quantity: float,
        unit_cost: float,
        unit_price: float,
        now: datetime,
        actor_type: str,
        actor_id: int | None,
        comment: str | None,
    ) -> dict[str, Any]:
        ...

    def return_to_supplier_stock(
        self,
        *,
        warehouse_id: int,
        article: str,
        part_name: str | None,
        quantity: float,
        unit_cost: float,
        unit_price: float,
        supplier_id: int | None,
        now: datetime,
        actor_type: str,
        actor_id: int | None,
        reason: str | None,
        comment: str | None,
    ) -> dict[str, Any]:
        ...

    def write_off_stock(
        self,
        *,
        warehouse_id: int,
        article: str,
        part_name: str | None,
        quantity: float,
        unit_cost: float,
        unit_price: float,
        now: datetime,
        actor_type: str,
        actor_id: int | None,
        reason: str | None,
        comment: str | None,
    ) -> dict[str, Any]:
        ...

    def inventory_set_stock(
        self,
        *,
        warehouse_id: int,
        article: str,
        part_name: str | None,
        counted_quantity: float,
        unit_cost: float,
        unit_price: float,
        now: datetime,
        actor_type: str,
        actor_id: int | None,
        reason: str | None,
        comment: str | None,
    ) -> dict[str, Any]:
        ...