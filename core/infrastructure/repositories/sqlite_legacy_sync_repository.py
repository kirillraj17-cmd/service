from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from core.domain.legacy_mapping import map_legacy_status

ROOT = Path(__file__).resolve().parents[3]


# ============================================================================
# Helpers
# ============================================================================

def _db_path() -> str:
    """
    Определяет путь к БД.

    Приоритет:
    1. CORE_DB_PATH — для тестов ядра;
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


def _currency() -> str:
    """
    Возвращает валюту из config.CURRENCY, если возможно.
    Иначе RUB.
    """
    try:
        import config  # type: ignore
        value = getattr(config, "CURRENCY", None)
        if value:
            return str(value)
    except Exception:
        pass

    return os.getenv("CURRENCY", "RUB")


def _json(value: Any) -> str:
    return json.dumps(
        value if value is not None else {},
        ensure_ascii=False,
        default=str,
    )


def _float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _int_or_none(value: Any) -> int | None:
    try:
        if value is None or value == "":
            return None
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _normalize_dt(value: Any, fallback: str) -> str:
    """
    Нормализует дату/время в ISO-подобный текст.

    Если значение пустое — возвращает fallback.
    """
    if value is None:
        return fallback

    raw = str(value).strip()
    if not raw:
        return fallback

    # Часто в старых данных встречается формат:
    # 2026-09-15 18:00:00
    # Приводим к:
    # 2026-09-15T18:00:00
    if " " in raw and "T" not in raw:
        raw = raw.replace(" ", "T", 1)

    return raw


def _scheduled_at(booking: dict[str, Any]) -> str | None:
    """
    Собирает scheduled_at из booking_date и booking_time.
    """
    d = booking.get("booking_date")
    t = booking.get("booking_time")

    if not d:
        return None

    d = str(d).strip()
    if not d:
        return None

    if not t:
        return d

    t = str(t).strip()
    if not t:
        return d

    if len(t) == 5:
        return f"{d}T{t}:00"

    if len(t) == 8:
        return f"{d}T{t}"

    return f"{d}T{t}"


# ============================================================================
# Repository
# ============================================================================

class SqliteLegacySyncRepository:
    """
    SQLite-реализация переноса старых bookings в core_orders.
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
    # Introspection / counts
    # ------------------------------------------------------------------------

    def legacy_bookings_table_exists(self) -> bool:
        with closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type='table' AND name='bookings'
                """
            ).fetchone()
            return row is not None

    def count_legacy_bookings(self) -> int | None:
        if not self.legacy_bookings_table_exists():
            return None

        with closing(self._connect()) as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM bookings").fetchone()
            return int(row["c"]) if row else 0

    def count_core_orders(self) -> int:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM core_orders").fetchone()
            return int(row["c"]) if row else 0

    def count_missing_bookings(self) -> int:
        if not self.legacy_bookings_table_exists():
            return 0

        with closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS c
                FROM bookings b
                LEFT JOIN core_orders o ON o.booking_id = b.id
                WHERE o.id IS NULL
                """
            ).fetchone()
            return int(row["c"]) if row else 0

    def get_missing_bookings(self, limit: int = 500) -> list[dict[str, Any]]:
        if not self.legacy_bookings_table_exists():
            return []

        limit = max(1, int(limit or 500))

        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT b.*
                FROM bookings b
                LEFT JOIN core_orders o ON o.booking_id = b.id
                WHERE o.id IS NULL
                ORDER BY b.id ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

            return [dict(row) for row in rows]

    # ------------------------------------------------------------------------
    # Create core order from legacy booking
    # ------------------------------------------------------------------------

    def create_core_order_from_booking(
        self,
        booking: dict[str, Any],
        now: datetime,
    ) -> int | None:
        """
        Создаёт core_order из старой booking.

        Возвращает:
        - order_id, если создан;
        - None, если заказ для этой booking уже существует.
        """
        booking_id = _int_or_none(booking.get("id"))
        if booking_id is None or booking_id <= 0:
            raise ValueError(f"Некорректный booking id: {booking.get('id')!r}")

        status = map_legacy_status(booking.get("status"))

        now_iso = now.isoformat()
        created_at = _normalize_dt(booking.get("created_at"), now_iso)

        completed_at_raw = booking.get("completed_at")
        completed_at: str | None = None

        if status == "completed" and completed_at_raw:
            completed_at = _normalize_dt(completed_at_raw, "")
            if not completed_at:
                completed_at = None

        price_service = _float(booking.get("price_service"))
        price_parts = _float(booking.get("price_parts"))
        total_amount = price_service + price_parts

        paid_amount = 0.0
        debt_amount = max(0.0, total_amount - paid_amount)

        number = (
            f"ORD-{now.strftime('%Y%m%d')}-"
            f"{booking_id:08d}-"
            f"{uuid.uuid4().hex[:6].upper()}"
        )

        fields: dict[str, Any] = {
            "number": number,
            "booking_id": booking_id,
            "status": status,
            "service_type": booking.get("service_type"),
            "scheduled_at": _scheduled_at(booking),

            "master_id": _int_or_none(booking.get("master_id")),

            "mileage": _int_or_none(booking.get("mileage")),
            "work_done_text": booking.get("work_done"),
            "parts_used_text": booking.get("parts_used"),
            "manager_comment": booking.get("manager_comment"),
            "notes": booking.get("comment"),

            "total_amount": total_amount,
            "paid_amount": paid_amount,
            "debt_amount": debt_amount,
            "cost_amount": 0.0,
            "margin_amount": 0.0,

            "currency": _currency(),
            "completed_at": completed_at,

            "version": 1,
            "created_at": created_at,
            "updated_at": now_iso,
        }

        base_event_payload: dict[str, Any] = {
            "source": "legacy_backfill",
            "booking_id": booking_id,
            "booking_status": booking.get("status"),
            "mapped_status": status,
            "full_name": booking.get("full_name"),
            "phone": booking.get("phone"),
            "vehicle_type": booking.get("vehicle_type"),
            "vehicle_model": booking.get("vehicle_model"),
            "service_type": booking.get("service_type"),
            "scheduled_at": fields["scheduled_at"],
            "master_id": fields["master_id"],
            "master_name": booking.get("master_name"),
            "mileage": fields["mileage"],
            "work_done_text": fields["work_done_text"],
            "parts_used_text": fields["parts_used_text"],
            "manager_comment": fields["manager_comment"],
            "comment": fields["notes"],
            "price_service": price_service,
            "price_parts": price_parts,
            "total_amount": total_amount,
            "completed_at": completed_at,
            "created_at": created_at,
        }

        with self._tx() as conn:
            existing = conn.execute(
                "SELECT id FROM core_orders WHERE booking_id = ?",
                (booking_id,),
            ).fetchone()

            if existing:
                return None

            cols = list(fields.keys())
            vals = [fields[c] for c in cols]

            sql = (
                f"INSERT INTO core_orders ({', '.join(cols)}) "
                f"VALUES ({', '.join(['?'] * len(cols))})"
            )

            cur = conn.execute(sql, vals)
            order_id = int(cur.lastrowid or 0)

            if order_id <= 0:
                raise RuntimeError("Не удалось получить ID созданного core_order")

            event_payload = dict(base_event_payload)
            event_payload.update({
                "order_id": order_id,
                "order_number": number,
            })

            # История начального статуса.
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
                    None,
                    status,
                    "system",
                    None,
                    "legacy_backfill",
                    "backfill",
                    "Перенос из legacy bookings",
                    now_iso,
                ),
            )

            # Доменное событие.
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
                    _json(event_payload),
                    "system",
                    None,
                    "backfill",
                    now_iso,
                ),
            )

            # Аудит.
            audit_details = dict(event_payload)
            audit_details.update({
                "action": "legacy_backfill.create_order",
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
                    "system",
                    None,
                    "legacy_backfill",
                    "order.created",
                    "order",
                    order_id,
                    None,
                    _json({"status": status}),
                    _json(audit_details),
                    "backfill",
                    now_iso,
                ),
            )

            return order_id