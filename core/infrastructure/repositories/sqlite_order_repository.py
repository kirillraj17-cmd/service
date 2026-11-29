from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from core.domain.order import OrderStatus

ROOT = Path(__file__).resolve().parents[3]


ALLOWED_ORDER_COLUMNS = {
    "number",
    "booking_id",
    "lead_id",
    "client_id",
    "vehicle_id",
    "status",
    "service_type",
    "scheduled_at",
    "accepted_at",
    "diagnosed_at",
    "estimate_sent_at",
    "approved_at",
    "waiting_parts_since",
    "started_at",
    "completed_at",
    "ready_at",
    "delivered_at",
    "closed_at",
    "cancelled_at",
    "cancel_reason",
    "master_id",
    "manager_id",
    "mileage",
    "work_done_text",
    "parts_used_text",
    "manager_comment",
    "notes",
    "total_amount",
    "paid_amount",
    "debt_amount",
    "cost_amount",
    "margin_amount",
    "currency",
    "warranty_until",
    "version",
    "created_at",
    "updated_at",
}


def _db_path() -> str:
    """
    Определяет путь к БД.

    Приоритет:
    1. CORE_DB_PATH — специально для тестов ядра;
    2. config.DB_PATH;
    3. DB_PATH;
    4. servicebot.sqlite3 в корне проекта.
    """
    env = os.getenv("CORE_DB_PATH")
    if env:
        p = Path(env)
    else:
        cfg_db = None
        try:
            import config  # type: ignore
            cfg_db = getattr(config, "DB_PATH", None)
        except Exception:
            cfg_db = None

        if cfg_db:
            p = Path(str(cfg_db))
        else:
            p = Path(os.getenv("DB_PATH", str(ROOT / "servicebot.sqlite3")))

    if not p.is_absolute():
        p = ROOT / p

    return str(p)


def _json(value: Any) -> str:
    return json.dumps(
        value if value is not None else {},
        ensure_ascii=False,
        default=str,
    )


def _prepare_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    return value


class SqliteOrderRepository:
    """
    SQLite-реализация OrderRepository.

    Важно:
    - каждая операция использует короткую транзакцию;
    - transition_order атомарно меняет статус, пишет history/event/audit;
    - если статус изменился параллельно, transition_order вернёт None.
    """

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or _db_path()

    # ------------------------------------------------------------------------
    # Connection / transaction helpers
    # ------------------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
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
        conn = self._connect()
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
    # Number generation
    # ------------------------------------------------------------------------

    def generate_order_number(self, now: datetime) -> str:
        """
        Генерирует человекочитаемый номер заказа.

        Формат:
        ORD-YYYYMMDD-XXXXXXXX
        """
        return f"ORD-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}"

    # ------------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------------

    def get_order(self, order_id: int) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM core_orders WHERE id = ?",
                (order_id,),
            ).fetchone()
            return dict(row) if row else None

    def get_order_by_booking_id(self, booking_id: int) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM core_orders WHERE booking_id = ?",
                (booking_id,),
            ).fetchone()
            return dict(row) if row else None

    # ------------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------------

    def create_order(
        self,
        fields: dict[str, Any],
        event_payload: dict[str, Any],
        actor_type: str,
        actor_id: int | None,
        channel: str | None,
        now: datetime,
    ) -> int:
        cols: list[str] = []
        vals: list[Any] = []

        for key, value in fields.items():
            if key in ALLOWED_ORDER_COLUMNS:
                cols.append(key)
                vals.append(_prepare_value(value))

        if not cols:
            raise ValueError("Пустой набор полей для создания заказа")

        sql = (
            f"INSERT INTO core_orders ({', '.join(cols)}) "
            f"VALUES ({', '.join(['?'] * len(cols))})"
        )

        with self._tx() as conn:
            cur = conn.execute(sql, vals)
            order_id = int(cur.lastrowid or 0)

            if order_id <= 0:
                raise RuntimeError("Не удалось получить ID созданного заказа")

            payload = dict(event_payload or {})
            payload.update({
                "order_id": order_id,
                "number": fields.get("number"),
                "status": fields.get("status"),
            })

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
                    "order.created",
                    "order",
                    order_id,
                    _json(payload),
                    actor_type,
                    actor_id,
                    channel,
                    now.isoformat(),
                ),
            )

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
                    "order.created",
                    "order",
                    order_id,
                    None,
                    _json({"status": fields.get("status")}),
                    _json(payload),
                    channel,
                    now.isoformat(),
                ),
            )

            return order_id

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
        set_parts = [
            "status = ?",
            "updated_at = ?",
            "version = version + 1",
        ]
        params: list[Any] = [
            to_status,
            now.isoformat(),
        ]

        ts_field = self._status_timestamp_field(to_status)
        if ts_field:
            set_parts.append(f"{ts_field} = ?")
            params.append(now.isoformat())

        if to_status == OrderStatus.CANCELLED.value and comment is not None:
            set_parts.append("cancel_reason = ?")
            params.append(comment)

        params.extend([order_id, from_status])

        sql = (
            f"UPDATE core_orders SET {', '.join(set_parts)} "
            "WHERE id = ? AND status = ?"
        )

        with self._tx() as conn:
            cur = conn.execute(sql, params)

            # Optimistic concurrency / race protection.
            if cur.rowcount == 0:
                return None

            conn.execute(
                """
                INSERT INTO core_order_status_history (
                    order_id,
                    from_status,
                    to_status,
                    actor_type,
                    actor_id,
                    actor_name,
                    channel,
                    comment,
                    created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order_id,
                    from_status,
                    to_status,
                    actor_type,
                    actor_id,
                    actor_name,
                    channel,
                    comment,
                    now.isoformat(),
                ),
            )

            payload = dict(event_payload or {})
            payload.update({
                "order_id": order_id,
                "from_status": from_status,
                "to_status": to_status,
            })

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
                    now.isoformat(),
                ),
            )

            details = dict(audit_details or {})
            details.update({
                "order_id": order_id,
                "from_status": from_status,
                "to_status": to_status,
            })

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
                    actor_name,
                    audit_action,
                    "order",
                    order_id,
                    _json({"status": from_status}),
                    _json({"status": to_status}),
                    _json(details),
                    channel,
                    now.isoformat(),
                ),
            )

            row = conn.execute(
                "SELECT * FROM core_orders WHERE id = ?",
                (order_id,),
            ).fetchone()

            return dict(row) if row else None

    # ------------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------------

    @staticmethod
    def _status_timestamp_field(to_status: str) -> str | None:
        mapping = {
            OrderStatus.CONFIRMED.value: "accepted_at",
            OrderStatus.APPROVED.value: "approved_at",
            OrderStatus.IN_PROGRESS.value: "started_at",
            OrderStatus.COMPLETED.value: "completed_at",
            OrderStatus.CANCELLED.value: "cancelled_at",
        }
        return mapping.get(to_status)