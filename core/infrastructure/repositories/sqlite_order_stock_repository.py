from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from core.infrastructure.sqlite_common import connect_readonly, resolve_db_path


def _json(value: Any) -> str:
    return json.dumps(
        value if value is not None else {},
        ensure_ascii=False,
        default=str,
    )


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_int(value: Any) -> int | None:
    try:
        if value is None or value == "":
            return None
        return int(float(value))
    except (TypeError, ValueError):
        return None


class SqliteOrderStockRepository:
    """
    SQLite-реализация интеграции core-заказов и склада.
    """

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or resolve_db_path()

    # ------------------------------------------------------------------------
    # Connection / transaction helpers
    # ------------------------------------------------------------------------

    def _connect_write(self) -> sqlite3.Connection:
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.isolation_level = None

        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")

        try:
            conn.execute("PRAGMA journal_mode=WAL")
        except Exception:
            pass

        return conn

    def _connect_read(self) -> sqlite3.Connection:
        return connect_readonly(self.db_path)

    @contextmanager
    def _tx(self):
        conn = self._connect_write()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------------------
    # Order read
    # ------------------------------------------------------------------------

    def get_order(self, order_id: int) -> dict[str, Any] | None:
        order_id = int(order_id)

        with closing(self._connect_read()) as conn:
            row = conn.execute(
                "SELECT * FROM core_orders WHERE id = ?",
                (order_id,),
            ).fetchone()

            return dict(row) if row else None

    def get_order_by_booking_id(self, booking_id: int) -> dict[str, Any] | None:
        booking_id = int(booking_id)

        with closing(self._connect_read()) as conn:
            row = conn.execute(
                "SELECT * FROM core_orders WHERE booking_id = ?",
                (booking_id,),
            ).fetchone()

            return dict(row) if row else None

    # ------------------------------------------------------------------------
    # Order parts
    # ------------------------------------------------------------------------

    def list_order_parts(self, order_id: int) -> list[dict[str, Any]]:
        """
        Возвращает нормализованные запчасти заказа, у которых есть артикул.

        Без артикула складская операция невозможна, поэтому такие строки
        в интеграции не участвуют.
        """
        order_id = int(order_id)

        with closing(self._connect_read()) as conn:
            rows = conn.execute(
                """
                SELECT
                    id,
                    order_id,
                    article,
                    part_name,
                    quantity,
                    unit_price,
                    unit_cost,
                    status
                FROM core_order_parts
                WHERE order_id = ?
                  AND article IS NOT NULL
                  AND TRIM(article) <> ''
                ORDER BY id ASC
                """,
                (order_id,),
            ).fetchall()

            return [dict(row) for row in rows]

    # ------------------------------------------------------------------------
    # Reservations
    # ------------------------------------------------------------------------

    def get_active_reserved_qty(self, order_id: int, article: str) -> float:
        order_id = int(order_id)
        article = str(article or "").strip()

        if not article:
            return 0.0

        with closing(self._connect_read()) as conn:
            row = conn.execute(
                """
                SELECT COALESCE(SUM(quantity), 0) AS qty
                FROM core_stock_reservations
                WHERE order_id = ?
                  AND article = ?
                  AND status = 'reserved'
                """,
                (order_id, article),
            ).fetchone()

            return _to_float(row["qty"] if row else 0.0)

    def list_active_reservations(self, order_id: int) -> list[dict[str, Any]]:
        order_id = int(order_id)

        with closing(self._connect_read()) as conn:
            rows = conn.execute(
                """
                SELECT
                    article,
                    COALESCE(SUM(quantity), 0) AS quantity
                FROM core_stock_reservations
                WHERE order_id = ?
                  AND status = 'reserved'
                GROUP BY article
                ORDER BY article ASC
                """,
                (order_id,),
            ).fetchall()

            return [dict(row) for row in rows]

    # ------------------------------------------------------------------------
    # Part status updates
    # ------------------------------------------------------------------------

    def update_part_reserved(self, part_id: int, now: datetime) -> None:
        part_id = int(part_id)
        now_iso = now.isoformat()

        with self._tx() as conn:
            conn.execute(
                """
                UPDATE core_order_parts
                SET status = 'reserved',
                    reserved_at = COALESCE(reserved_at, ?),
                    updated_at = ?
                WHERE id = ?
                  AND status NOT IN ('installed', 'consumed', 'returned', 'cancelled')
                """,
                (now_iso, now_iso, part_id),
            )

    def update_part_installed(self, part_id: int, now: datetime) -> None:
        part_id = int(part_id)
        now_iso = now.isoformat()

        with self._tx() as conn:
            conn.execute(
                """
                UPDATE core_order_parts
                SET status = 'installed',
                    installed_at = COALESCE(installed_at, ?),
                    updated_at = ?
                WHERE id = ?
                """,
                (now_iso, now_iso, part_id),
            )

    def update_part_cancelled(self, part_id: int, now: datetime) -> None:
        part_id = int(part_id)
        now_iso = now.isoformat()

        with self._tx() as conn:
            conn.execute(
                """
                UPDATE core_order_parts
                SET status = 'cancelled',
                    updated_at = ?
                WHERE id = ?
                  AND status NOT IN ('installed', 'consumed', 'returned')
                """,
                (now_iso, part_id),
            )

    # ------------------------------------------------------------------------
    # Event / audit
    # ------------------------------------------------------------------------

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
        order_id = int(order_id)
        now_iso = now.isoformat()

        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO core_domain_events (
                    event_type,
                    aggregate_type,
                    aggregate_id,
                    payload_json,
                    actor_type,
                    actor_id,
                    channel,
                    created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_type,
                    "order",
                    order_id,
                    _json(payload),
                    actor_type,
                    actor_id,
                    channel,
                    now_iso,
                ),
            )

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
        order_id = int(order_id)
        now_iso = now.isoformat()

        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO core_audit_events (
                    actor_type,
                    actor_id,
                    actor_name,
                    action,
                    entity_type,
                    entity_id,
                    old_json,
                    new_json,
                    details,
                    channel,
                    created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    actor_type,
                    actor_id,
                    None,
                    action,
                    "order",
                    order_id,
                    None,
                    None,
                    _json(details),
                    channel,
                    now_iso,
                ),
            )

    # ------------------------------------------------------------------------
    # Candidates / status
    # ------------------------------------------------------------------------

    def list_candidate_order_ids(
        self,
        limit: int = 1000,
    ) -> list[int]:
        limit = max(1, int(limit or 1000))

        with closing(self._connect_read()) as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT o.id
                FROM core_orders o
                JOIN core_order_parts p
                  ON p.order_id = o.id
                WHERE o.status IN ('approved', 'in_progress', 'completed', 'cancelled')
                  AND p.article IS NOT NULL
                  AND TRIM(p.article) <> ''
                ORDER BY o.id ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

            return [int(row["id"]) for row in rows]

    def status_counts(self) -> dict[str, int]:
        with closing(self._connect_read()) as conn:
            row = conn.execute(
                """
                SELECT
                    (
                        SELECT COUNT(*)
                        FROM core_orders
                        WHERE status IN ('approved', 'in_progress')
                    ) AS active_orders,

                    (
                        SELECT COUNT(*)
                        FROM core_orders
                        WHERE status = 'completed'
                    ) AS completed_orders,

                    (
                        SELECT COUNT(*)
                        FROM core_orders
                        WHERE status = 'cancelled'
                    ) AS cancelled_orders,

                    (
                        SELECT COUNT(*)
                        FROM core_order_parts
                        WHERE article IS NOT NULL
                          AND TRIM(article) <> ''
                    ) AS parts_with_article,

                    (
                        SELECT COUNT(*)
                        FROM core_stock_reservations
                        WHERE status = 'reserved'
                    ) AS active_reservations
                """
            ).fetchone()

            return {
                "active_orders": int(row["active_orders"] or 0),
                "completed_orders": int(row["completed_orders"] or 0),
                "cancelled_orders": int(row["cancelled_orders"] or 0),
                "parts_with_article": int(row["parts_with_article"] or 0),
                "active_reservations": int(row["active_reservations"] or 0),
            }