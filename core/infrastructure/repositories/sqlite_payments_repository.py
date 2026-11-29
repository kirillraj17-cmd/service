from __future__ import annotations

import json
import math
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from core.infrastructure.sqlite_common import connect_readonly, resolve_db_path


EPS = 1e-6


def _json(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False, default=str)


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


class SqlitePaymentsRepository:
    """SQLite-реализация финансового контура core-заказа."""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or resolve_db_path()

    # ------------------------------------------------------------------ conn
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

    # ------------------------------------------------------------- events
    @staticmethod
    def _write_event(conn, order_id, event_type, payload, actor_type, actor_id, channel, now):
        conn.execute(
            """
            INSERT INTO core_domain_events (
                event_type, aggregate_type, aggregate_id, payload_json,
                actor_type, actor_id, channel, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (event_type, "order", int(order_id), _json(payload),
             actor_type, actor_id, channel, now.isoformat()),
        )

    @staticmethod
    def _write_audit(conn, order_id, action, details, actor_type, actor_id, channel, now):
        conn.execute(
            """
            INSERT INTO core_audit_events (
                actor_type, actor_id, actor_name, action, entity_type, entity_id,
                old_json, new_json, details, channel, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("system" if actor_type is None else actor_type, actor_id, None,
             action, "order", int(order_id), None, None, _json(details),
             channel, now.isoformat()),
        )

    # ------------------------------------------------------------- reads
    def get_order(self, order_id: int) -> dict[str, Any] | None:
        with closing(self._connect_read()) as conn:
            row = conn.execute("SELECT * FROM core_orders WHERE id = ?", (int(order_id),)).fetchone()
            return dict(row) if row else None

    def list_payments(self, order_id: int) -> list[dict[str, Any]]:
        with closing(self._connect_read()) as conn:
            rows = conn.execute(
                "SELECT * FROM core_payments WHERE order_id = ? ORDER BY id ASC",
                (int(order_id),),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_payment(self, payment_id: int) -> dict[str, Any] | None:
        with closing(self._connect_read()) as conn:
            row = conn.execute("SELECT * FROM core_payments WHERE id = ?", (int(payment_id),)).fetchone()
            return dict(row) if row else None

    def list_all_payments(self, *, order_id=None, direction=None, status=None,
                          method=None, page=1, per_page=50) -> dict[str, Any]:
        page = max(1, int(page or 1))
        per_page = max(1, min(500, int(per_page or 50)))
        where, params = [], []
        if order_id is not None:
            where.append("order_id = ?"); params.append(int(order_id))
        if direction:
            where.append("direction = ?"); params.append(str(direction))
        if status:
            where.append("status = ?"); params.append(str(status))
        if method:
            where.append("method = ?"); params.append(str(method))
        where_sql = ("WHERE " + " AND ".join(where)) if where else ""

        with closing(self._connect_read()) as conn:
            total = int(conn.execute(
                f"SELECT COUNT(*) AS c FROM core_payments {where_sql}", params
            ).fetchone()["c"] or 0)
            pages = max(1, math.ceil(total / per_page)) if total else 1
            if page > pages:
                page = pages
            offset = (page - 1) * per_page
            rows = conn.execute(
                f"SELECT * FROM core_payments {where_sql} ORDER BY id DESC LIMIT ? OFFSET ?",
                [*params, per_page, offset],
            ).fetchall()
            return {"items": [dict(r) for r in rows], "total": total,
                    "page": page, "pages": pages, "per_page": per_page}

    def has_any_payments(self, order_id: int) -> bool:
        with closing(self._connect_read()) as conn:
            row = conn.execute(
                "SELECT 1 FROM core_payments WHERE order_id = ? LIMIT 1", (int(order_id),)
            ).fetchone()
            return row is not None

    def sum_paid(self, order_id: int) -> float:
        """paid = SUM(in completed) - SUM(out completed)."""
        with closing(self._connect_read()) as conn:
            row = conn.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN direction='in'  AND status='completed' THEN amount ELSE 0 END), 0) AS inp,
                    COALESCE(SUM(CASE WHEN direction='out' AND status='completed' THEN amount ELSE 0 END), 0) AS outp
                FROM core_payments
                WHERE order_id = ?
                """,
                (int(order_id),),
            ).fetchone()
            inp = _to_float(row["inp"] if row else 0)
            outp = _to_float(row["outp"] if row else 0)
            return inp - outp

    # ------------------------------------------------------------- writes
    def create_payment(self, *, order_id, direction, amount, status, currency,
                       method, paid_at, comment, legacy_ref, actor_type, actor_id,
                       actor_name, channel, now) -> int:
        direction = str(direction or "in").strip().lower()
        status = str(status or "completed").strip().lower()
        now_iso = now.isoformat()
        paid_at = paid_at or now_iso

        with self._tx() as conn:
            cur = conn.execute(
                """
                INSERT INTO core_payments (
                    order_id, direction, status, amount, currency, method, paid_at,
                    comment, legacy_ref, actor_type, actor_id, actor_name, channel,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (int(order_id), direction, status, float(amount), currency or "RUB",
                 method, paid_at, comment, legacy_ref, actor_type, actor_id,
                 actor_name, channel, now_iso, now_iso),
            )
            payment_id = int(cur.lastrowid or 0)

            payload = {
                "payment_id": payment_id, "order_id": int(order_id),
                "direction": direction, "status": status, "amount": float(amount),
                "method": method, "currency": currency, "paid_at": paid_at,
            }
            event = "payment.created" if direction == "in" else "payment.refund_created"
            self._write_event(conn, order_id, event, payload, actor_type, actor_id, channel, now)
            self._write_audit(conn, order_id, event, payload, actor_type, actor_id, channel, now)
            return payment_id

    def void_payment(self, payment_id: int, now: datetime) -> bool:
        payment_id = int(payment_id)
        now_iso = now.isoformat()
        with self._tx() as conn:
            row = conn.execute(
                "SELECT order_id, status FROM core_payments WHERE id = ?", (payment_id,)
            ).fetchone()
            if not row:
                return False
            if str(row["status"]).lower() == "void":
                return True
            conn.execute(
                "UPDATE core_payments SET status='void', updated_at=? WHERE id=?",
                (now_iso, payment_id),
            )
            payload = {"payment_id": payment_id, "order_id": int(row["order_id"]), "action": "void"}
            self._write_event(conn, row["order_id"], "payment.voided", payload,
                              "system", None, "payments", now)
            self._write_audit(conn, row["order_id"], "payment.voided", payload,
                              "system", None, "payments", now)
            return True

    def recalc_order_paid(self, order_id: int, now: datetime) -> dict[str, Any]:
        order_id = int(order_id)
        paid = self.sum_paid(order_id)
        now_iso = now.isoformat()
        with self._tx() as conn:
            order = conn.execute(
                "SELECT total_amount, paid_amount FROM core_orders WHERE id = ?", (order_id,)
            ).fetchone()
            if not order:
                return {"ok": False, "error": "order_not_found", "order_id": order_id}
            total = _to_float(order["total_amount"])
            debt = max(0.0, total - paid)
            conn.execute(
                "UPDATE core_orders SET paid_amount=?, debt_amount=?, updated_at=?, version=version+1 WHERE id=?",
                (paid, debt, now_iso, order_id),
            )
            payload = {"order_id": order_id, "paid_amount": paid, "debt_amount": debt, "total_amount": total}
            self._write_event(conn, order_id, "order.paid_recalculated", payload,
                              "system", None, "payments", now)
            self._write_audit(conn, order_id, "order.paid_recalculated", payload,
                              "system", None, "payments", now)
            return {"ok": True, **payload}

    def migrate_legacy_paid(self, *, dry_run, actor_type, actor_id, channel, now) -> dict[str, Any]:
        """
        Для заказов с paid_amount>0 и без платежей создаёт один legacy in-payment,
        затем пересчитывает paid/debt. Идемпотентно.
        """
        summary = {"ok": True, "dry_run": dry_run, "candidates": 0, "migrated": 0,
                   "skipped_has_payments": 0, "skipped_zero": 0, "failed": 0, "errors": []}
        now_iso = now.isoformat()
        with closing(self._connect_read()) as conn:
            rows = conn.execute(
                """
                SELECT id, paid_amount FROM core_orders
                WHERE COALESCE(paid_amount, 0) > 0
                ORDER BY id ASC
                """
            ).fetchall()
        summary["candidates"] = len(rows)

        for row in rows:
            order_id = int(row["id"])
            paid = _to_float(row["paid_amount"])
            if paid <= EPS:
                summary["skipped_zero"] += 1
                continue
            if self.has_any_payments(order_id):
                summary["skipped_has_payments"] += 1
                continue
            if dry_run:
                summary["migrated"] += 1
                continue
            try:
                self.create_payment(
                    order_id=order_id, direction="in", amount=paid, status="completed",
                    currency="RUB", method="legacy", paid_at=now_iso,
                    comment="Перенос legacy paid_amount в core_payments",
                    legacy_ref=f"legacy_paid:{order_id}",
                    actor_type=actor_type, actor_id=actor_id, actor_name=None, channel=channel,
                    now=now,
                )
                self.recalc_order_paid(order_id, now)
                summary["migrated"] += 1
            except Exception as e:
                summary["failed"] += 1
                summary["errors"].append({"order_id": order_id, "error": str(e)})

        summary["ok"] = summary["failed"] == 0
        summary["errors"] = summary["errors"][:50]
        return summary

    def status_counts(self) -> dict[str, int]:
        with closing(self._connect_read()) as conn:
            row = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM core_payments) AS total,
                    (SELECT COUNT(*) FROM core_payments WHERE direction='in'  AND status='completed') AS in_completed,
                    (SELECT COUNT(*) FROM core_payments WHERE direction='out' AND status='completed') AS out_completed,
                    (SELECT COUNT(*) FROM core_payments WHERE status='void') AS voided,
                    (SELECT COUNT(*) FROM core_payments WHERE status='pending') AS pending,
                    (SELECT COUNT(DISTINCT order_id) FROM core_payments) AS orders_with_payments,
                    (SELECT COUNT(*) FROM core_orders WHERE COALESCE(paid_amount,0)>0) AS orders_with_paid,
                    (SELECT COALESCE(SUM(amount),0) FROM core_payments WHERE direction='in' AND status='completed') AS sum_in,
                    (SELECT COALESCE(SUM(amount),0) FROM core_payments WHERE direction='out' AND status='completed') AS sum_out
                """
            ).fetchone()
            return {
                "total": int(row["total"] or 0),
                "in_completed": int(row["in_completed"] or 0),
                "out_completed": int(row["out_completed"] or 0),
                "voided": int(row["voided"] or 0),
                "pending": int(row["pending"] or 0),
                "orders_with_payments": int(row["orders_with_payments"] or 0),
                "orders_with_paid": int(row["orders_with_paid"] or 0),
                "sum_in": _to_float(row["sum_in"]),
                "sum_out": _to_float(row["sum_out"]),
            }