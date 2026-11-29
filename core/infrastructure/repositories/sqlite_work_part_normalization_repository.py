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


class SqliteWorkPartNormalizationRepository:
    """
    SQLite-реализация нормализации работ/запчастей core-заказа.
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
    # Read helpers
    # ------------------------------------------------------------------------

    def get_order(self, order_id: int) -> dict[str, Any] | None:
        with closing(connect_readonly(self.db_path)) as conn:
            row = conn.execute(
                "SELECT * FROM core_orders WHERE id = ?",
                (int(order_id),),
            ).fetchone()
            return dict(row) if row else None

    def get_order_by_booking_id(self, booking_id: int) -> dict[str, Any] | None:
        with closing(connect_readonly(self.db_path)) as conn:
            row = conn.execute(
                "SELECT * FROM core_orders WHERE booking_id = ?",
                (int(booking_id),),
            ).fetchone()
            return dict(row) if row else None

    def count_works(self, order_id: int) -> int:
        with closing(connect_readonly(self.db_path)) as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM core_order_works WHERE order_id = ?",
                (int(order_id),),
            ).fetchone()
            return int(row["c"] if row else 0)

    def count_parts(self, order_id: int) -> int:
        with closing(connect_readonly(self.db_path)) as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM core_order_parts WHERE order_id = ?",
                (int(order_id),),
            ).fetchone()
            return int(row["c"] if row else 0)

    # ------------------------------------------------------------------------
    # Catalog lookup
    # ------------------------------------------------------------------------

    def lookup_work(self, name: str) -> dict[str, Any] | None:
        """
        Ищет работу в старом каталоге works по названию.

        Если таблица отсутствует или запрос не удался — возвращает None.
        """
        name = str(name or "").strip()
        if not name:
            return None

        try:
            with closing(connect_readonly(self.db_path)) as conn:
                row = conn.execute(
                    """
                    SELECT *
                    FROM works
                    WHERE lower(name) = lower(?)
                    LIMIT 1
                    """,
                    (name,),
                ).fetchone()

                if row:
                    return dict(row)

                row = conn.execute(
                    """
                    SELECT *
                    FROM works
                    WHERE name LIKE ?
                    LIMIT 1
                    """,
                    (f"%{name}%",),
                ).fetchone()

                return dict(row) if row else None
        except Exception:
            return None

    def lookup_part(self, name: str) -> dict[str, Any] | None:
        """
        Ищет запчасть в старом каталоге parts по артикулу или названию.

        Если таблица отсутствует или запрос не удался — возвращает None.
        """
        name = str(name or "").strip()
        if not name:
            return None

        try:
            with closing(connect_readonly(self.db_path)) as conn:
                row = conn.execute(
                    """
                    SELECT *
                    FROM parts
                    WHERE article = ?
                       OR lower(name) = lower(?)
                    LIMIT 1
                    """,
                    (name, name),
                ).fetchone()

                if row:
                    return dict(row)

                row = conn.execute(
                    """
                    SELECT *
                    FROM parts
                    WHERE name LIKE ?
                       OR article LIKE ?
                    LIMIT 1
                    """,
                    (f"%{name}%", f"%{name}%"),
                ).fetchone()

                return dict(row) if row else None
        except Exception:
            return None

    # ------------------------------------------------------------------------
    # Event / audit helpers
    # ------------------------------------------------------------------------

    @staticmethod
    def _write_event(
        conn: sqlite3.Connection,
        order_id: int,
        event_type: str,
        payload: dict[str, Any],
        now: datetime,
    ) -> None:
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
                int(order_id),
                _json(payload),
                "system",
                None,
                "normalization",
                now.isoformat(),
            ),
        )

    @staticmethod
    def _write_audit(
        conn: sqlite3.Connection,
        order_id: int,
        action: str,
        details: dict[str, Any],
        now: datetime,
    ) -> None:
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
                "system",
                None,
                "normalization",
                action,
                "order",
                int(order_id),
                None,
                None,
                _json(details),
                "normalization",
                now.isoformat(),
            ),
        )

    # ------------------------------------------------------------------------
    # Write: works
    # ------------------------------------------------------------------------

    def replace_works(
        self,
        order_id: int,
        rows: list[dict[str, Any]],
        now: datetime,
    ) -> int:
        """
        Полностью заменяет нормализованные работы заказа.

        Возвращает количество вставленных строк.
        """
        order_id = int(order_id)

        if not rows:
            return 0

        with self._tx() as conn:
            conn.execute(
                "DELETE FROM core_order_works WHERE order_id = ?",
                (order_id,),
            )

            for row in rows:
                conn.execute(
                    """
                    INSERT INTO core_order_works (
                        order_id,
                        work_code,
                        work_name,
                        category,
                        model,
                        norm_hours,
                        actual_hours,
                        quantity,
                        unit_price,
                        amount,
                        unit_cost,
                        cost_amount,
                        master_id,
                        status,
                        notes,
                        created_at,
                        updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        order_id,
                        row.get("work_code"),
                        row.get("work_name") or "",
                        row.get("category"),
                        row.get("model"),
                        _to_float(row.get("norm_hours")),
                        _to_float(row.get("actual_hours")),
                        _to_float(row.get("quantity"), 1.0),
                        _to_float(row.get("unit_price")),
                        _to_float(row.get("amount")),
                        _to_float(row.get("unit_cost")),
                        _to_float(row.get("cost_amount")),
                        _to_int(row.get("master_id")),
                        row.get("status") or "planned",
                        row.get("notes"),
                        now.isoformat(),
                        now.isoformat(),
                    ),
                )

            self._write_event(
                conn,
                order_id,
                "order.works_normalized",
                {
                    "order_id": order_id,
                    "count": len(rows),
                    "source": "work_done_text",
                },
                now,
            )

            self._write_audit(
                conn,
                order_id,
                "order.works_normalized",
                {
                    "order_id": order_id,
                    "count": len(rows),
                    "source": "work_done_text",
                },
                now,
            )

            return len(rows)

    # ------------------------------------------------------------------------
    # Write: parts
    # ------------------------------------------------------------------------

    def replace_parts(
        self,
        order_id: int,
        rows: list[dict[str, Any]],
        now: datetime,
    ) -> int:
        """
        Полностью заменяет нормализованные запчасти заказа.

        Возвращает количество вставленных строк.
        """
        order_id = int(order_id)

        if not rows:
            return 0

        with self._tx() as conn:
            conn.execute(
                "DELETE FROM core_order_parts WHERE order_id = ?",
                (order_id,),
            )

            for row in rows:
                conn.execute(
                    """
                    INSERT INTO core_order_parts (
                        order_id,
                        article,
                        part_name,
                        category,
                        model,
                        quantity,
                        unit_price,
                        amount,
                        unit_cost,
                        cost_amount,
                        supplier_id,
                        warehouse_id,
                        batch_id,
                        status,
                        notes,
                        created_at,
                        updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        order_id,
                        row.get("article"),
                        row.get("part_name") or "",
                        row.get("category"),
                        row.get("model"),
                        _to_float(row.get("quantity"), 1.0),
                        _to_float(row.get("unit_price")),
                        _to_float(row.get("amount")),
                        _to_float(row.get("unit_cost")),
                        _to_float(row.get("cost_amount")),
                        _to_int(row.get("supplier_id")),
                        _to_int(row.get("warehouse_id")),
                        row.get("batch_id"),
                        row.get("status") or "planned",
                        row.get("notes"),
                        now.isoformat(),
                        now.isoformat(),
                    ),
                )

            self._write_event(
                conn,
                order_id,
                "order.parts_normalized",
                {
                    "order_id": order_id,
                    "count": len(rows),
                    "source": "parts_used_text",
                },
                now,
            )

            self._write_audit(
                conn,
                order_id,
                "order.parts_normalized",
                {
                    "order_id": order_id,
                    "count": len(rows),
                    "source": "parts_used_text",
                },
                now,
            )

            return len(rows)

    # ------------------------------------------------------------------------
    # Recalculate totals from normalized rows
    # ------------------------------------------------------------------------

    def recalc_totals(self, order_id: int, now: datetime) -> bool:
        """
        Пересчитывает total_amount / cost_amount / margin_amount / debt_amount
        на основании нормализованных работ и запчастей.

        Возвращает True, если пересчёт выполнен.
        """
        order_id = int(order_id)

        with self._tx() as conn:
            order = conn.execute(
                "SELECT paid_amount FROM core_orders WHERE id = ?",
                (order_id,),
            ).fetchone()

            if not order:
                return False

            works_sum = conn.execute(
                """
                SELECT COALESCE(SUM(amount), 0) AS s,
                       COALESCE(SUM(cost_amount), 0) AS c,
                       COUNT(*) AS n
                FROM core_order_works
                WHERE order_id = ?
                """,
                (order_id,),
            ).fetchone()

            parts_sum = conn.execute(
                """
                SELECT COALESCE(SUM(amount), 0) AS s,
                       COALESCE(SUM(cost_amount), 0) AS c,
                       COUNT(*) AS n
                FROM core_order_parts
                WHERE order_id = ?
                """,
                (order_id,),
            ).fetchone()

            works_count = int(works_sum["n"] if works_sum else 0)
            parts_count = int(parts_sum["n"] if parts_sum else 0)

            if works_count == 0 and parts_count == 0:
                return False

            works_amount = _to_float(works_sum["s"] if works_sum else 0)
            parts_amount = _to_float(parts_sum["s"] if parts_sum else 0)
            works_cost = _to_float(works_sum["c"] if works_sum else 0)
            parts_cost = _to_float(parts_sum["c"] if parts_sum else 0)

            total_amount = works_amount + parts_amount
            cost_amount = works_cost + parts_cost
            margin_amount = total_amount - cost_amount

            paid_amount = _to_float(order["paid_amount"])
            debt_amount = max(0.0, total_amount - paid_amount)

            conn.execute(
                """
                UPDATE core_orders
                SET total_amount = ?,
                    cost_amount = ?,
                    margin_amount = ?,
                    debt_amount = ?,
                    updated_at = ?,
                    version = version + 1
                WHERE id = ?
                """,
                (
                    total_amount,
                    cost_amount,
                    margin_amount,
                    debt_amount,
                    now.isoformat(),
                    order_id,
                ),
            )

            payload = {
                "order_id": order_id,
                "works_count": works_count,
                "parts_count": parts_count,
                "works_amount": works_amount,
                "parts_amount": parts_amount,
                "total_amount": total_amount,
                "cost_amount": cost_amount,
                "margin_amount": margin_amount,
                "debt_amount": debt_amount,
            }

            self._write_event(
                conn,
                order_id,
                "order.totals_recalculated",
                payload,
                now,
            )

            self._write_audit(
                conn,
                order_id,
                "order.totals_recalculated",
                payload,
                now,
            )

            return True

    # ------------------------------------------------------------------------
    # Candidates / status
    # ------------------------------------------------------------------------

    def list_candidate_order_ids(
        self,
        limit: int = 1000,
        force: bool = False,
    ) -> list[int]:
        limit = max(1, int(limit or 1000))

        where = [
            """
            (
                COALESCE(work_done_text, '') <> ''
                OR COALESCE(parts_used_text, '') <> ''
            )
            """
        ]

        if not force:
            where.append(
                """
                (
                    NOT EXISTS (
                        SELECT 1
                        FROM core_order_works w
                        WHERE w.order_id = core_orders.id
                    )
                    OR NOT EXISTS (
                        SELECT 1
                        FROM core_order_parts p
                        WHERE p.order_id = core_orders.id
                    )
                )
                """
            )

        sql = f"""
            SELECT id
            FROM core_orders
            WHERE {' AND '.join(where)}
            ORDER BY id ASC
            LIMIT ?
        """

        with closing(connect_readonly(self.db_path)) as conn:
            rows = conn.execute(sql, (limit,)).fetchall()
            return [int(row["id"]) for row in rows]

    def list_order_ids_with_normalized(
        self,
        limit: int = 100000,
    ) -> list[int]:
        """
        Возвращает ID заказов, у которых уже есть нормализованные работы или запчасти.

        Используется для режима --recalc-all.
        """
        limit = max(1, int(limit or 100000))

        sql = """
            SELECT o.id
            FROM core_orders o
            WHERE EXISTS (
                SELECT 1
                FROM core_order_works w
                WHERE w.order_id = o.id
            )
            OR EXISTS (
                SELECT 1
                FROM core_order_parts p
                WHERE p.order_id = o.id
            )
            ORDER BY o.id ASC
            LIMIT ?
        """

        with closing(connect_readonly(self.db_path)) as conn:
            rows = conn.execute(sql, (limit,)).fetchall()
            return [int(row["id"]) for row in rows]

    def status(self) -> dict[str, int]:
        with closing(connect_readonly(self.db_path)) as conn:
            row = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM core_orders) AS total_orders,

                    (
                        SELECT COUNT(*)
                        FROM core_orders
                        WHERE COALESCE(work_done_text, '') <> ''
                           OR COALESCE(parts_used_text, '') <> ''
                    ) AS text_orders,

                    (
                        SELECT COUNT(DISTINCT order_id)
                        FROM core_order_works
                    ) AS orders_with_works,

                    (
                        SELECT COUNT(DISTINCT order_id)
                        FROM core_order_parts
                    ) AS orders_with_parts,

                    (
                        SELECT COUNT(*)
                        FROM core_orders o
                        WHERE (
                                COALESCE(o.work_done_text, '') <> ''
                                OR COALESCE(o.parts_used_text, '') <> ''
                              )
                          AND NOT EXISTS (
                                SELECT 1
                                FROM core_order_works w
                                WHERE w.order_id = o.id
                              )
                          AND NOT EXISTS (
                                SELECT 1
                                FROM core_order_parts p
                                WHERE p.order_id = o.id
                              )
                    ) AS missing_orders,

                    (
                        SELECT COUNT(*)
                        FROM core_orders o
                        WHERE EXISTS (
                                SELECT 1
                                FROM core_order_works w
                                WHERE w.order_id = o.id
                              )
                           OR EXISTS (
                                SELECT 1
                                FROM core_order_parts p
                                WHERE p.order_id = o.id
                              )
                    ) AS normalized_orders,

                    (SELECT COUNT(*) FROM core_order_works) AS total_work_rows,
                    (SELECT COUNT(*) FROM core_order_parts) AS total_part_rows
                """
            ).fetchone()

            return {
                "total_orders": int(row["total_orders"] or 0),
                "text_orders": int(row["text_orders"] or 0),
                "orders_with_works": int(row["orders_with_works"] or 0),
                "orders_with_parts": int(row["orders_with_parts"] or 0),
                "missing_orders": int(row["missing_orders"] or 0),
                "normalized_orders": int(row["normalized_orders"] or 0),
                "total_work_rows": int(row["total_work_rows"] or 0),
                "total_part_rows": int(row["total_part_rows"] or 0),
            }