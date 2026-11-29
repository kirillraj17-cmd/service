from __future__ import annotations

import math
import sqlite3
from contextlib import closing
from typing import Any

from core.infrastructure.sqlite_common import connect_readonly, resolve_db_path


class SqliteCoreOrderReadRepository:
    """
    SQLite-реализация чтения core-заказов.

    Важно:
    - не изменяет данные;
    - безопасно читает core_orders;
    - при наличии старой таблицы bookings подтягивает клиента для отображения.
    """

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or resolve_db_path()

    # ------------------------------------------------------------------------
    # Connection helpers
    # ------------------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        return connect_readonly(self.db_path)

    @staticmethod
    def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
        row = conn.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type='table' AND name=?
            """,
            (table,),
        ).fetchone()
        return row is not None

    # ------------------------------------------------------------------------
    # List
    # ------------------------------------------------------------------------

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
        page = max(1, int(page or 1))
        per_page = max(1, min(200, int(per_page or 25)))

        where: list[str] = []
        params: list[Any] = []

        with closing(self._connect()) as conn:
            has_bookings = self._table_exists(conn, "bookings")

            if has_bookings:
                select = """
                    o.*,
                    b.full_name AS client_name,
                    b.phone AS client_phone,
                    b.vehicle_type AS client_vehicle_type,
                    b.vehicle_model AS client_vehicle_model,
                    b.master_name AS legacy_master_name
                """
                join = "LEFT JOIN bookings b ON b.id = o.booking_id"
            else:
                select = """
                    o.*,
                    NULL AS client_name,
                    NULL AS client_phone,
                    NULL AS client_vehicle_type,
                    NULL AS client_vehicle_model,
                    NULL AS legacy_master_name
                """
                join = ""

            base = f"FROM core_orders o {join}".strip()

            if status:
                where.append("o.status = ?")
                params.append(str(status).strip())

            if search:
                term = str(search).strip()
                if term:
                    like = f"%{term}%"

                    cols = [
                        "o.number",
                        "o.service_type",
                        "o.work_done_text",
                        "o.parts_used_text",
                        "o.manager_comment",
                        "o.notes",
                    ]

                    if has_bookings:
                        cols.extend([
                            "b.full_name",
                            "b.phone",
                        ])

                    where.append(
                        "(" + " OR ".join(f"{col} LIKE ?" for col in cols) + ")"
                    )
                    params.extend([like] * len(cols))

            if date_from:
                value = str(date_from).strip()
                if value:
                    where.append("date(o.scheduled_at) >= date(?)")
                    params.append(value)

            if date_to:
                value = str(date_to).strip()
                if value:
                    where.append("date(o.scheduled_at) <= date(?)")
                    params.append(value)

            where_sql = ("WHERE " + " AND ".join(where)) if where else ""

            count_sql = f"""
                SELECT COUNT(*) AS c
                {base}
                {where_sql}
            """

            total_row = conn.execute(count_sql, params).fetchone()
            total = int(total_row["c"] if total_row else 0)

            pages = max(1, math.ceil(total / per_page)) if total else 1
            if page > pages:
                page = pages

            offset = (page - 1) * per_page

            data_sql = f"""
                SELECT {select}
                {base}
                {where_sql}
                ORDER BY o.created_at DESC, o.id DESC
                LIMIT ? OFFSET ?
            """

            rows = conn.execute(
                data_sql,
                [*params, per_page, offset],
            ).fetchall()

            items = [dict(row) for row in rows]

            return {
                "items": items,
                "total": total,
                "page": page,
                "pages": pages,
                "per_page": per_page,
            }

    # ------------------------------------------------------------------------
    # Detail
    # ------------------------------------------------------------------------

    def get_order(self, order_id: int) -> dict[str, Any] | None:
        order_id = int(order_id)

        with closing(self._connect()) as conn:
            has_bookings = self._table_exists(conn, "bookings")

            if has_bookings:
                select = """
                    o.*,
                    b.full_name AS client_name,
                    b.phone AS client_phone,
                    b.vehicle_type AS client_vehicle_type,
                    b.vehicle_model AS client_vehicle_model,
                    b.master_name AS legacy_master_name,
                    b.comment AS legacy_client_comment,
                    b.mileage AS legacy_mileage,
                    b.work_done AS legacy_work_done,
                    b.parts_used AS legacy_parts_used,
                    b.manager_comment AS legacy_manager_comment,
                    b.price_service AS legacy_price_service,
                    b.price_parts AS legacy_price_parts
                """
                join = "LEFT JOIN bookings b ON b.id = o.booking_id"
            else:
                select = """
                    o.*,
                    NULL AS client_name,
                    NULL AS client_phone,
                    NULL AS client_vehicle_type,
                    NULL AS client_vehicle_model,
                    NULL AS legacy_master_name,
                    NULL AS legacy_client_comment,
                    NULL AS legacy_mileage,
                    NULL AS legacy_work_done,
                    NULL AS legacy_parts_used,
                    NULL AS legacy_manager_comment,
                    NULL AS legacy_price_service,
                    NULL AS legacy_price_parts
                """
                join = ""

            base = f"FROM core_orders o {join}".strip()

            row = conn.execute(
                f"""
                SELECT {select}
                {base}
                WHERE o.id = ?
                """,
                (order_id,),
            ).fetchone()

            return dict(row) if row else None

    # ------------------------------------------------------------------------
    # History / events / audit
    # ------------------------------------------------------------------------

    def get_status_history(
        self,
        order_id: int,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        order_id = int(order_id)
        limit = max(1, min(500, int(limit or 100)))

        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM core_order_status_history
                WHERE order_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (order_id, limit),
            ).fetchall()

            return [dict(row) for row in rows]

    def get_events(
        self,
        order_id: int,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        order_id = int(order_id)
        limit = max(1, min(500, int(limit or 100)))

        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM core_domain_events
                WHERE aggregate_type = 'order'
                  AND aggregate_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (order_id, limit),
            ).fetchall()

            return [dict(row) for row in rows]

    def get_audit(
        self,
        order_id: int,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        order_id = int(order_id)
        limit = max(1, min(500, int(limit or 100)))

        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM core_audit_events
                WHERE entity_type = 'order'
                  AND entity_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (order_id, limit),
            ).fetchall()

            return [dict(row) for row in rows]

    # ------------------------------------------------------------------------
    # Normalized works / parts
    # ------------------------------------------------------------------------

    def get_order_works(self, order_id: int) -> list[dict[str, Any]]:
        order_id = int(order_id)

        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM core_order_works
                WHERE order_id = ?
                ORDER BY id ASC
                """,
                (order_id,),
            ).fetchall()

            return [dict(row) for row in rows]

    def get_order_parts(self, order_id: int) -> list[dict[str, Any]]:
        order_id = int(order_id)

        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM core_order_parts
                WHERE order_id = ?
                ORDER BY id ASC
                """,
                (order_id,),
            ).fetchall()

            return [dict(row) for row in rows]

    # ------------------------------------------------------------------------
    # Aggregations
    # ------------------------------------------------------------------------

    def counts_by_status(self) -> dict[str, int]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT status, COUNT(*) AS count
                FROM core_orders
                GROUP BY status
                """
            ).fetchall()

            return {
                str(row["status"]): int(row["count"])
                for row in rows
            }