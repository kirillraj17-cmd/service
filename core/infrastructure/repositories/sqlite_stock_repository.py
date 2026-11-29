from __future__ import annotations

import json
import math
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from core.domain.stock import (
    NEGATIVE_ON_HAND_TYPES,
    ON_HAND_EFFECT,
    POSITIVE_ON_HAND_TYPES,
    ReservationStatus,
    normalize_article,
)
from core.infrastructure.sqlite_common import connect_readonly, resolve_db_path


EPS = 1e-6
CHUNK_SIZE = 500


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


def _now_iso(now: datetime | None) -> str:
    if now is None:
        return datetime.now().isoformat()
    return now.isoformat()


def _chunks(seq: list[Any], size: int):
    size = max(1, int(size))
    for i in range(0, len(seq), size):
        yield seq[i:i + size]


def _unique_articles(articles: list[str] | None) -> list[str]:
    if not articles:
        return []

    seen: set[str] = set()
    out: list[str] = []

    for raw in articles:
        article = normalize_article(raw)
        if not article or article in seen:
            continue
        seen.add(article)
        out.append(article)

    return out


class SqliteStockRepository:
    """
    SQLite-реализация складского ядра.

    Принципы:
    - core_stock_movements — журнал движений;
    - core_stock_reservations — активные резервы;
    - core_stock_balances — проекция остатков;
    - qty_on_hand считается из движений;
    - qty_reserved считается из активных резервов;
    - qty_available = qty_on_hand - qty_reserved.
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
    # SQL helpers
    # ------------------------------------------------------------------------

    @staticmethod
    def _on_hand_case_sql(column: str = "quantity") -> str:
        pos = ",".join(f"'{t}'" for t in POSITIVE_ON_HAND_TYPES)
        neg = ",".join(f"'{t}'" for t in NEGATIVE_ON_HAND_TYPES)

        return (
            f"SUM(CASE WHEN movement_type IN ({pos}) THEN {column} ELSE 0 END) - "
            f"SUM(CASE WHEN movement_type IN ({neg}) THEN {column} ELSE 0 END)"
        )

    @staticmethod
    def _result(ok: bool, **kwargs: Any) -> dict[str, Any]:
        return {"ok": ok, **kwargs}

    # ------------------------------------------------------------------------
    # Warehouse helpers
    # ------------------------------------------------------------------------

    def ensure_default_warehouse(self) -> int:
        """
        Гарантирует наличие хотя бы одного склада и возвращает ID склада по умолчанию.
        """
        with self._tx() as conn:
            row = conn.execute(
                """
                SELECT id
                FROM core_warehouses
                WHERE is_default = 1
                ORDER BY id
                LIMIT 1
                """
            ).fetchone()

            if row:
                return int(row["id"])

            row = conn.execute(
                """
                SELECT id
                FROM core_warehouses
                ORDER BY id
                LIMIT 1
                """
            ).fetchone()

            if row:
                warehouse_id = int(row["id"])
                conn.execute(
                    "UPDATE core_warehouses SET is_default = 1 WHERE id = ?",
                    (warehouse_id,),
                )
                return warehouse_id

            cur = conn.execute(
                """
                INSERT INTO core_warehouses (name, is_default, is_active)
                VALUES (?, 1, 1)
                """,
                ("Основной склад",),
            )

            return int(cur.lastrowid or 0)

    def get_default_warehouse_id(self) -> int:
        return self.ensure_default_warehouse()

    # ------------------------------------------------------------------------
    # Balance helpers
    # ------------------------------------------------------------------------

    def _ensure_balance_conn(
        self,
        conn: sqlite3.Connection,
        warehouse_id: int,
        article: str,
        part_name: str | None,
        now: datetime | None,
    ) -> None:
        now_iso = _now_iso(now)
        article = normalize_article(article)

        conn.execute(
            """
            INSERT OR IGNORE INTO core_stock_balances (
                warehouse_id,
                article,
                part_name,
                qty_on_hand,
                qty_reserved,
                qty_available,
                updated_at
            ) VALUES (?, ?, ?, 0, 0, 0, ?)
            """,
            (warehouse_id, article, part_name or "", now_iso),
        )

        if part_name:
            conn.execute(
                """
                UPDATE core_stock_balances
                SET part_name = COALESCE(NULLIF(part_name, ''), ?)
                WHERE warehouse_id = ? AND article = ?
                """,
                (part_name, warehouse_id, article),
            )

    def _get_balance_conn(
        self,
        conn: sqlite3.Connection,
        warehouse_id: int,
        article: str,
    ) -> dict[str, Any] | None:
        row = conn.execute(
            """
            SELECT *
            FROM core_stock_balances
            WHERE warehouse_id = ? AND article = ?
            """,
            (warehouse_id, normalize_article(article)),
        ).fetchone()

        return dict(row) if row else None

    def get_balance(self, warehouse_id: int, article: str) -> dict[str, Any] | None:
        article = normalize_article(article)

        with closing(self._connect_read()) as conn:
            return self._get_balance_conn(conn, int(warehouse_id), article)

    def ensure_balance(
        self,
        warehouse_id: int,
        article: str,
        part_name: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        article = normalize_article(article)

        with self._tx() as conn:
            self._ensure_balance_conn(conn, int(warehouse_id), article, part_name, now)
            return self._get_balance_conn(conn, int(warehouse_id), article)

    def bulk_ensure_balances(
        self,
        warehouse_id: int,
        rows: list[tuple[str, str | None]],
        now: datetime,
    ) -> int:
        """
        Массово создаёт нулевые балансы для списка артикулов.

        rows: [(article, part_name), ...]
        Возвращает количество обработанных уникальных артикулов.
        """
        clean: list[tuple[str, str | None]] = []
        seen: set[str] = set()

        for raw_article, raw_name in rows or []:
            article = normalize_article(raw_article)
            if not article or article in seen:
                continue

            seen.add(article)
            name = str(raw_name or "").strip() or None
            clean.append((article, name))

        if not clean:
            return 0

        now_iso = now.isoformat()

        with self._tx() as conn:
            conn.executemany(
                """
                INSERT OR IGNORE INTO core_stock_balances (
                    warehouse_id,
                    article,
                    part_name,
                    qty_on_hand,
                    qty_reserved,
                    qty_available,
                    updated_at
                ) VALUES (?, ?, ?, 0, 0, 0, ?)
                """,
                [
                    (warehouse_id, article, name or "", now_iso)
                    for article, name in clean
                ],
            )

            conn.executemany(
                """
                UPDATE core_stock_balances
                SET part_name = COALESCE(NULLIF(part_name, ''), ?)
                WHERE warehouse_id = ? AND article = ?
                """,
                [
                    (name, warehouse_id, article)
                    for article, name in clean
                    if name
                ],
            )

        return len(clean)

    def _current_on_hand_conn(
        self,
        conn: sqlite3.Connection,
        warehouse_id: int,
        article: str,
    ) -> float:
        article = normalize_article(article)

        row = conn.execute(
            """
            SELECT qty_on_hand
            FROM core_stock_balances
            WHERE warehouse_id = ? AND article = ?
            """,
            (warehouse_id, article),
        ).fetchone()

        if row:
            return _to_float(row["qty_on_hand"])

        expr = self._on_hand_case_sql()
        row = conn.execute(
            f"""
            SELECT {expr} AS on_hand
            FROM core_stock_movements
            WHERE warehouse_id = ? AND article = ?
            """,
            (warehouse_id, article),
        ).fetchone()

        return _to_float(row["on_hand"] if row else 0.0)

    def get_on_hand(self, warehouse_id: int, article: str) -> float:
        article = normalize_article(article)

        with closing(self._connect_read()) as conn:
            return self._current_on_hand_conn(conn, int(warehouse_id), article)

    def bulk_get_on_hand(
        self,
        warehouse_id: int,
        articles: list[str],
    ) -> dict[str, float]:
        """
        Массово возвращает qty_on_hand для списка артикулов.
        """
        unique = _unique_articles(articles)
        if not unique:
            return {}

        result: dict[str, float] = {}

        with closing(self._connect_read()) as conn:
            for chunk in _chunks(unique, CHUNK_SIZE):
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"""
                    SELECT article, qty_on_hand
                    FROM core_stock_balances
                    WHERE warehouse_id = ?
                      AND article IN ({placeholders})
                    """,
                    [warehouse_id, *chunk],
                ).fetchall()

                for row in rows:
                    article = normalize_article(row["article"])
                    if article:
                        result[article] = _to_float(row["qty_on_hand"])

            missing = [article for article in unique if article not in result]

            if missing:
                expr = self._on_hand_case_sql()

                for chunk in _chunks(missing, CHUNK_SIZE):
                    placeholders = ",".join("?" for _ in chunk)
                    rows = conn.execute(
                        f"""
                        SELECT article, {expr} AS on_hand
                        FROM core_stock_movements
                        WHERE warehouse_id = ?
                          AND article IN ({placeholders})
                        GROUP BY article
                        """,
                        [warehouse_id, *chunk],
                    ).fetchall()

                    for row in rows:
                        article = normalize_article(row["article"])
                        if article:
                            result[article] = _to_float(row["on_hand"])

        for article in unique:
            result.setdefault(article, 0.0)

        return result

    def _current_reserved_conn(
        self,
        conn: sqlite3.Connection,
        warehouse_id: int,
        article: str,
    ) -> float:
        article = normalize_article(article)

        row = conn.execute(
            """
            SELECT COALESCE(SUM(quantity), 0) AS reserved
            FROM core_stock_reservations
            WHERE warehouse_id = ?
              AND article = ?
              AND status = ?
            """,
            (warehouse_id, article, ReservationStatus.RESERVED),
        ).fetchone()

        return _to_float(row["reserved"] if row else 0.0)

    def _current_order_reserved_conn(
        self,
        conn: sqlite3.Connection,
        warehouse_id: int,
        order_id: int,
        article: str,
    ) -> float:
        article = normalize_article(article)

        row = conn.execute(
            """
            SELECT COALESCE(SUM(quantity), 0) AS reserved
            FROM core_stock_reservations
            WHERE warehouse_id = ?
              AND order_id = ?
              AND article = ?
              AND status = ?
            """,
            (warehouse_id, int(order_id), article, ReservationStatus.RESERVED),
        ).fetchone()

        return _to_float(row["reserved"] if row else 0.0)

    def _refresh_reserved_conn(
        self,
        conn: sqlite3.Connection,
        warehouse_id: int,
        article: str,
        now: datetime,
    ) -> None:
        article = normalize_article(article)
        now_iso = now.isoformat()

        conn.execute(
            """
            UPDATE core_stock_balances
            SET qty_reserved = (
                    SELECT COALESCE(SUM(quantity), 0)
                    FROM core_stock_reservations
                    WHERE warehouse_id = core_stock_balances.warehouse_id
                      AND article = core_stock_balances.article
                      AND status = ?
                ),
                updated_at = ?
            WHERE warehouse_id = ? AND article = ?
            """,
            (ReservationStatus.RESERVED, now_iso, warehouse_id, article),
        )

        conn.execute(
            """
            UPDATE core_stock_balances
            SET qty_available = qty_on_hand - qty_reserved,
                updated_at = ?
            WHERE warehouse_id = ? AND article = ?
            """,
            (now_iso, warehouse_id, article),
        )

    # ------------------------------------------------------------------------
    # Movement helpers
    # ------------------------------------------------------------------------

    def has_any_movements(self, warehouse_id: int, article: str) -> bool:
        article = normalize_article(article)

        with closing(self._connect_read()) as conn:
            row = conn.execute(
                """
                SELECT 1
                FROM core_stock_movements
                WHERE warehouse_id = ? AND article = ?
                LIMIT 1
                """,
                (warehouse_id, article),
            ).fetchone()

            return row is not None

    def articles_with_movements(
        self,
        warehouse_id: int,
        articles: list[str],
    ) -> set[str]:
        """
        Массово возвращает множество артикулов, по которым уже есть движения.
        """
        unique = _unique_articles(articles)
        if not unique:
            return set()

        out: set[str] = set()

        with closing(self._connect_read()) as conn:
            for chunk in _chunks(unique, CHUNK_SIZE):
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"""
                    SELECT DISTINCT article
                    FROM core_stock_movements
                    WHERE warehouse_id = ?
                      AND article IN ({placeholders})
                    """,
                    [warehouse_id, *chunk],
                ).fetchall()

                for row in rows:
                    article = normalize_article(row["article"])
                    if article:
                        out.add(article)

        return out

    def _insert_movement_conn(
        self,
        conn: sqlite3.Connection,
        *,
        warehouse_id: int,
        article: str,
        part_name: str | None,
        movement_type: str,
        quantity: float,
        unit_cost: float = 0.0,
        unit_price: float = 0.0,
        order_id: int | None = None,
        supplier_id: int | None = None,
        purchase_id: int | None = None,
        document_id: int | None = None,
        related_movement_id: int | None = None,
        actor_type: str = "system",
        actor_id: int | None = None,
        actor_name: str | None = None,
        reason: str | None = None,
        comment: str | None = None,
        now: datetime,
    ) -> int:
        article = normalize_article(article)

        if quantity <= EPS:
            raise ValueError("Количество складского движения должно быть больше нуля")

        now_iso = now.isoformat()

        cur = conn.execute(
            """
            INSERT INTO core_stock_movements (
                warehouse_id,
                article,
                part_name,
                movement_type,
                quantity,
                unit_cost,
                unit_price,
                order_id,
                supplier_id,
                purchase_id,
                document_id,
                related_movement_id,
                actor_type,
                actor_id,
                actor_name,
                reason,
                comment,
                created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                warehouse_id,
                article,
                part_name or "",
                movement_type,
                float(quantity),
                float(unit_cost or 0.0),
                float(unit_price or 0.0),
                order_id,
                supplier_id,
                purchase_id,
                document_id,
                related_movement_id,
                actor_type,
                actor_id,
                actor_name,
                reason,
                comment,
                now_iso,
            ),
        )

        movement_id = int(cur.lastrowid or 0)

        if movement_id <= 0:
            raise RuntimeError("Не удалось получить ID складского движения")

        self._ensure_balance_conn(conn, warehouse_id, article, part_name, now)

        effect = ON_HAND_EFFECT.get(movement_type, 0)
        delta = effect * float(quantity)

        if abs(delta) > EPS:
            conn.execute(
                """
                UPDATE core_stock_balances
                SET qty_on_hand = qty_on_hand + ?,
                    updated_at = ?
                WHERE warehouse_id = ? AND article = ?
                """,
                (delta, now_iso, warehouse_id, article),
            )

        conn.execute(
            """
            UPDATE core_stock_balances
            SET qty_available = qty_on_hand - qty_reserved,
                last_movement_id = ?,
                updated_at = ?
            WHERE warehouse_id = ? AND article = ?
            """,
            (movement_id, now_iso, warehouse_id, article),
        )

        event_payload = {
            "movement_id": movement_id,
            "warehouse_id": warehouse_id,
            "article": article,
            "part_name": part_name,
            "movement_type": movement_type,
            "quantity": float(quantity),
            "unit_cost": float(unit_cost or 0.0),
            "unit_price": float(unit_price or 0.0),
            "order_id": order_id,
            "supplier_id": supplier_id,
            "purchase_id": purchase_id,
            "reason": reason,
            "comment": comment,
        }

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
                f"stock.{movement_type}",
                "stock",
                movement_id,
                _json(event_payload),
                actor_type,
                actor_id,
                "stock_kernel",
                now_iso,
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
                actor_name,
                f"stock.{movement_type}",
                "stock_movement",
                movement_id,
                None,
                None,
                _json(event_payload),
                "stock_kernel",
                now_iso,
            ),
        )

        return movement_id

    # ------------------------------------------------------------------------
    # Reservation helpers
    # ------------------------------------------------------------------------

    def _consume_reservations_conn(
        self,
        conn: sqlite3.Connection,
        *,
        warehouse_id: int,
        order_id: int | None,
        article: str,
        quantity: float,
        movement_id: int,
        now: datetime,
    ) -> float:
        if order_id is None:
            return 0.0

        article = normalize_article(article)
        remaining = float(quantity)
        consumed = 0.0
        now_iso = now.isoformat()

        rows = conn.execute(
            """
            SELECT *
            FROM core_stock_reservations
            WHERE warehouse_id = ?
              AND order_id = ?
              AND article = ?
              AND status = ?
            ORDER BY id ASC
            """,
            (warehouse_id, int(order_id), article, ReservationStatus.RESERVED),
        ).fetchall()

        for row in rows:
            if remaining <= EPS:
                break

            res_id = int(row["id"])
            res_qty = _to_float(row["quantity"])
            take = min(res_qty, remaining)

            if take <= EPS:
                continue

            new_qty = res_qty - take

            if new_qty <= EPS:
                conn.execute(
                    """
                    UPDATE core_stock_reservations
                    SET status = ?,
                        consumed_at = ?,
                        stock_movement_id = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        ReservationStatus.CONSUMED,
                        now_iso,
                        movement_id,
                        now_iso,
                        res_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE core_stock_reservations
                    SET quantity = ?,
                        stock_movement_id = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (new_qty, movement_id, now_iso, res_id),
                )

            remaining -= take
            consumed += take

        return consumed

    def _release_reservations_conn(
        self,
        conn: sqlite3.Connection,
        *,
        warehouse_id: int,
        order_id: int,
        article: str,
        quantity: float,
        movement_id: int,
        now: datetime,
    ) -> float:
        article = normalize_article(article)
        remaining = float(quantity)
        released = 0.0
        now_iso = now.isoformat()

        rows = conn.execute(
            """
            SELECT *
            FROM core_stock_reservations
            WHERE warehouse_id = ?
              AND order_id = ?
              AND article = ?
              AND status = ?
            ORDER BY id ASC
            """,
            (warehouse_id, int(order_id), article, ReservationStatus.RESERVED),
        ).fetchall()

        for row in rows:
            if remaining <= EPS:
                break

            res_id = int(row["id"])
            res_qty = _to_float(row["quantity"])
            take = min(res_qty, remaining)

            if take <= EPS:
                continue

            new_qty = res_qty - take

            if new_qty <= EPS:
                conn.execute(
                    """
                    UPDATE core_stock_reservations
                    SET status = ?,
                        released_at = ?,
                        stock_movement_id = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        ReservationStatus.RELEASED,
                        now_iso,
                        movement_id,
                        now_iso,
                        res_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE core_stock_reservations
                    SET quantity = ?,
                        stock_movement_id = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (new_qty, movement_id, now_iso, res_id),
                )

            remaining -= take
            released += take

        return released

    # ------------------------------------------------------------------------
    # Public stock operations
    # ------------------------------------------------------------------------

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
        actor_type: str = "system",
        actor_id: int | None = None,
        reason: str | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        article = normalize_article(article)

        if not article:
            return self._result(False, error="article_required", message="Артикум не задан")

        if quantity < -EPS:
            return self._result(False, error="invalid_quantity", message="Количество не может быть отрицательным")

        with self._tx() as conn:
            if quantity <= EPS:
                self._ensure_balance_conn(conn, warehouse_id, article, part_name, now)
                balance = self._get_balance_conn(conn, warehouse_id, article)
                return self._result(True, movement_id=None, balance=balance)

            movement_id = self._insert_movement_conn(
                conn,
                warehouse_id=warehouse_id,
                article=article,
                part_name=part_name,
                movement_type="initial",
                quantity=quantity,
                unit_cost=unit_cost,
                unit_price=unit_price,
                actor_type=actor_type,
                actor_id=actor_id,
                reason=reason or "initial_stock",
                comment=comment,
                now=now,
            )

            balance = self._get_balance_conn(conn, warehouse_id, article)
            return self._result(True, movement_id=movement_id, balance=balance)

    def receive_stock(
        self,
        *,
        warehouse_id: int,
        article: str,
        part_name: str | None,
        quantity: float,
        unit_cost: float,
        unit_price: float,
        supplier_id: int | None = None,
        purchase_id: int | None = None,
        now: datetime,
        actor_type: str = "system",
        actor_id: int | None = None,
        reason: str | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        article = normalize_article(article)

        if not article:
            return self._result(False, error="article_required", message="Артикум не задан")

        if quantity <= EPS:
            return self._result(False, error="invalid_quantity", message="Количество должно быть больше нуля")

        with self._tx() as conn:
            movement_id = self._insert_movement_conn(
                conn,
                warehouse_id=warehouse_id,
                article=article,
                part_name=part_name,
                movement_type="purchase_in",
                quantity=quantity,
                unit_cost=unit_cost,
                unit_price=unit_price,
                supplier_id=supplier_id,
                purchase_id=purchase_id,
                actor_type=actor_type,
                actor_id=actor_id,
                reason=reason or "receive",
                comment=comment,
                now=now,
            )

            balance = self._get_balance_conn(conn, warehouse_id, article)
            return self._result(True, movement_id=movement_id, balance=balance)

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
        actor_type: str = "system",
        actor_id: int | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        article = normalize_article(article)

        if not article:
            return self._result(False, error="article_required", message="Артикум не задан")

        if quantity <= EPS:
            return self._result(False, error="invalid_quantity", message="Количество должно быть больше нуля")

        if not order_id:
            return self._result(False, error="order_required", message="Для резерва нужен order_id")

        with self._tx() as conn:
            on_hand = self._current_on_hand_conn(conn, warehouse_id, article)
            reserved = self._current_reserved_conn(conn, warehouse_id, article)
            available = on_hand - reserved

            if available + EPS < quantity:
                return self._result(
                    False,
                    error="insufficient_available",
                    message="Недостаточно свободного остатка",
                    details={
                        "article": article,
                        "on_hand": on_hand,
                        "reserved": reserved,
                        "available": available,
                        "requested": quantity,
                    },
                )

            movement_id = self._insert_movement_conn(
                conn,
                warehouse_id=warehouse_id,
                article=article,
                part_name=part_name,
                movement_type="reserve",
                quantity=quantity,
                unit_cost=unit_cost,
                unit_price=unit_price,
                order_id=int(order_id),
                actor_type=actor_type,
                actor_id=actor_id,
                reason="reserve",
                comment=comment,
                now=now,
            )

            now_iso = now.isoformat()

            cur = conn.execute(
                """
                INSERT INTO core_stock_reservations (
                    order_id,
                    warehouse_id,
                    article,
                    part_name,
                    quantity,
                    status,
                    reserved_at,
                    stock_movement_id,
                    comment,
                    created_at,
                    updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(order_id),
                    warehouse_id,
                    article,
                    part_name or "",
                    float(quantity),
                    ReservationStatus.RESERVED,
                    now_iso,
                    movement_id,
                    comment,
                    now_iso,
                    now_iso,
                ),
            )

            reservation_id = int(cur.lastrowid or 0)
            self._refresh_reserved_conn(conn, warehouse_id, article, now)

            balance = self._get_balance_conn(conn, warehouse_id, article)

            return self._result(
                True,
                movement_id=movement_id,
                reservation_id=reservation_id,
                balance=balance,
            )

    def unreserve_stock(
        self,
        *,
        warehouse_id: int,
        order_id: int,
        article: str,
        quantity: float,
        now: datetime,
        actor_type: str = "system",
        actor_id: int | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        article = normalize_article(article)

        if not article:
            return self._result(False, error="article_required", message="Артикум не задан")

        if quantity <= EPS:
            return self._result(False, error="invalid_quantity", message="Количество должно быть больше нуля")

        if not order_id:
            return self._result(False, error="order_required", message="Для снятия резерва нужен order_id")

        with self._tx() as conn:
            order_reserved = self._current_order_reserved_conn(
                conn,
                warehouse_id,
                int(order_id),
                article,
            )

            if order_reserved + EPS < quantity:
                return self._result(
                    False,
                    error="insufficient_reservation",
                    message="Недостаточно активного резерва для снятия",
                    details={
                        "article": article,
                        "order_id": order_id,
                        "order_reserved": order_reserved,
                        "requested": quantity,
                    },
                )

            movement_id = self._insert_movement_conn(
                conn,
                warehouse_id=warehouse_id,
                article=article,
                part_name=None,
                movement_type="unreserve",
                quantity=quantity,
                order_id=int(order_id),
                actor_type=actor_type,
                actor_id=actor_id,
                reason="unreserve",
                comment=comment,
                now=now,
            )

            released = self._release_reservations_conn(
                conn,
                warehouse_id=warehouse_id,
                order_id=int(order_id),
                article=article,
                quantity=quantity,
                movement_id=movement_id,
                now=now,
            )

            self._refresh_reserved_conn(conn, warehouse_id, article, now)
            balance = self._get_balance_conn(conn, warehouse_id, article)

            return self._result(
                True,
                movement_id=movement_id,
                released=released,
                balance=balance,
            )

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
        actor_type: str = "system",
        actor_id: int | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        article = normalize_article(article)

        if not article:
            return self._result(False, error="article_required", message="Артикум не задан")

        if quantity <= EPS:
            return self._result(False, error="invalid_quantity", message="Количество должно быть больше нуля")

        with self._tx() as conn:
            on_hand = self._current_on_hand_conn(conn, warehouse_id, article)

            if on_hand + EPS < quantity:
                return self._result(
                    False,
                    error="insufficient_stock",
                    message="Недостаточно остатка на складе",
                    details={
                        "article": article,
                        "on_hand": on_hand,
                        "requested": quantity,
                    },
                )

            movement_id = self._insert_movement_conn(
                conn,
                warehouse_id=warehouse_id,
                article=article,
                part_name=part_name,
                movement_type="consume",
                quantity=quantity,
                unit_cost=unit_cost,
                unit_price=unit_price,
                order_id=order_id,
                actor_type=actor_type,
                actor_id=actor_id,
                reason="consume",
                comment=comment,
                now=now,
            )

            consumed_from_reservations = self._consume_reservations_conn(
                conn,
                warehouse_id=warehouse_id,
                order_id=order_id,
                article=article,
                quantity=quantity,
                movement_id=movement_id,
                now=now,
            )

            self._refresh_reserved_conn(conn, warehouse_id, article, now)
            balance = self._get_balance_conn(conn, warehouse_id, article)

            return self._result(
                True,
                movement_id=movement_id,
                consumed_from_reservations=consumed_from_reservations,
                balance=balance,
            )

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
        actor_type: str = "system",
        actor_id: int | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        article = normalize_article(article)

        if not article:
            return self._result(False, error="article_required", message="Артикум не задан")

        if quantity <= EPS:
            return self._result(False, error="invalid_quantity", message="Количество должно быть больше нуля")

        with self._tx() as conn:
            movement_id = self._insert_movement_conn(
                conn,
                warehouse_id=warehouse_id,
                article=article,
                part_name=part_name,
                movement_type="return_from_client",
                quantity=quantity,
                unit_cost=unit_cost,
                unit_price=unit_price,
                order_id=order_id,
                actor_type=actor_type,
                actor_id=actor_id,
                reason="return_from_client",
                comment=comment,
                now=now,
            )

            balance = self._get_balance_conn(conn, warehouse_id, article)
            return self._result(True, movement_id=movement_id, balance=balance)

    def return_to_supplier_stock(
        self,
        *,
        warehouse_id: int,
        article: str,
        part_name: str | None,
        quantity: float,
        unit_cost: float,
        unit_price: float,
        supplier_id: int | None = None,
        now: datetime,
        actor_type: str = "system",
        actor_id: int | None = None,
        reason: str | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        article = normalize_article(article)

        if not article:
            return self._result(False, error="article_required", message="Артикум не задан")

        if quantity <= EPS:
            return self._result(False, error="invalid_quantity", message="Количество должно быть больше нуля")

        with self._tx() as conn:
            on_hand = self._current_on_hand_conn(conn, warehouse_id, article)

            if on_hand + EPS < quantity:
                return self._result(
                    False,
                    error="insufficient_stock",
                    message="Недостаточно остатка для возврата поставщику",
                    details={
                        "article": article,
                        "on_hand": on_hand,
                        "requested": quantity,
                    },
                )

            movement_id = self._insert_movement_conn(
                conn,
                warehouse_id=warehouse_id,
                article=article,
                part_name=part_name,
                movement_type="return_to_supplier",
                quantity=quantity,
                unit_cost=unit_cost,
                unit_price=unit_price,
                supplier_id=supplier_id,
                actor_type=actor_type,
                actor_id=actor_id,
                reason=reason or "return_to_supplier",
                comment=comment,
                now=now,
            )

            balance = self._get_balance_conn(conn, warehouse_id, article)
            return self._result(True, movement_id=movement_id, balance=balance)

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
        actor_type: str = "system",
        actor_id: int | None = None,
        reason: str | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        article = normalize_article(article)

        if not article:
            return self._result(False, error="article_required", message="Артикум не задан")

        if quantity <= EPS:
            return self._result(False, error="invalid_quantity", message="Количество должно быть больше нуля")

        with self._tx() as conn:
            on_hand = self._current_on_hand_conn(conn, warehouse_id, article)

            if on_hand + EPS < quantity:
                return self._result(
                    False,
                    error="insufficient_stock",
                    message="Недостаточно остатка для списания",
                    details={
                        "article": article,
                        "on_hand": on_hand,
                        "requested": quantity,
                    },
                )

            movement_id = self._insert_movement_conn(
                conn,
                warehouse_id=warehouse_id,
                article=article,
                part_name=part_name,
                movement_type="write_off",
                quantity=quantity,
                unit_cost=unit_cost,
                unit_price=unit_price,
                actor_type=actor_type,
                actor_id=actor_id,
                reason=reason or "write_off",
                comment=comment,
                now=now,
            )

            balance = self._get_balance_conn(conn, warehouse_id, article)
            return self._result(True, movement_id=movement_id, balance=balance)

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
        actor_type: str = "system",
        actor_id: int | None = None,
        reason: str | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        article = normalize_article(article)

        if not article:
            return self._result(False, error="article_required", message="Артикум не задан")

        if counted_quantity < -EPS:
            return self._result(
                False,
                error="invalid_quantity",
                message="Инвентарное количество не может быть отрицательным",
            )

        with self._tx() as conn:
            current = self._current_on_hand_conn(conn, warehouse_id, article)
            diff = float(counted_quantity) - current

            if abs(diff) <= EPS:
                self._ensure_balance_conn(conn, warehouse_id, article, part_name, now)
                balance = self._get_balance_conn(conn, warehouse_id, article)
                return self._result(
                    True,
                    movement_id=None,
                    diff=0.0,
                    balance=balance,
                    message="Расхождений нет",
                )

            if diff > 0:
                movement_id = self._insert_movement_conn(
                    conn,
                    warehouse_id=warehouse_id,
                    article=article,
                    part_name=part_name,
                    movement_type="inventory_gain",
                    quantity=diff,
                    unit_cost=unit_cost,
                    unit_price=unit_price,
                    actor_type=actor_type,
                    actor_id=actor_id,
                    reason=reason or "inventory_gain",
                    comment=comment,
                    now=now,
                )
            else:
                movement_id = self._insert_movement_conn(
                    conn,
                    warehouse_id=warehouse_id,
                    article=article,
                    part_name=part_name,
                    movement_type="inventory_loss",
                    quantity=abs(diff),
                    unit_cost=unit_cost,
                    unit_price=unit_price,
                    actor_type=actor_type,
                    actor_id=actor_id,
                    reason=reason or "inventory_loss",
                    comment=comment,
                    now=now,
                )

            balance = self._get_balance_conn(conn, warehouse_id, article)

            return self._result(
                True,
                movement_id=movement_id,
                diff=diff,
                balance=balance,
            )

    # ------------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------------

    def list_balances(
        self,
        *,
        warehouse_id: int | None = None,
        search: str | None = None,
        threshold: float | None = None,
        page: int = 1,
        per_page: int = 50,
    ) -> dict[str, Any]:
        page = max(1, int(page or 1))
        per_page = max(1, min(500, int(per_page or 50)))

        where: list[str] = []
        params: list[Any] = []

        if warehouse_id is not None:
            where.append("warehouse_id = ?")
            params.append(int(warehouse_id))

        if search:
            term = str(search).strip()
            if term:
                like = f"%{term}%"
                where.append("(article LIKE ? OR part_name LIKE ?)")
                params.extend([like, like])

        if threshold is not None:
            where.append("qty_available <= ?")
            params.append(float(threshold))

        where_sql = ("WHERE " + " AND ".join(where)) if where else ""

        with closing(self._connect_read()) as conn:
            total_row = conn.execute(
                f"""
                SELECT COUNT(*) AS c
                FROM core_stock_balances
                {where_sql}
                """,
                params,
            ).fetchone()

            total = int(total_row["c"] if total_row else 0)
            pages = max(1, math.ceil(total / per_page)) if total else 1

            if page > pages:
                page = pages

            offset = (page - 1) * per_page

            rows = conn.execute(
                f"""
                SELECT *
                FROM core_stock_balances
                {where_sql}
                ORDER BY qty_available ASC, article ASC
                LIMIT ? OFFSET ?
                """,
                [*params, per_page, offset],
            ).fetchall()

            return {
                "items": [dict(row) for row in rows],
                "total": total,
                "page": page,
                "pages": pages,
                "per_page": per_page,
            }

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
        page = max(1, int(page or 1))
        per_page = max(1, min(500, int(per_page or 50)))

        where: list[str] = []
        params: list[Any] = []

        if warehouse_id is not None:
            where.append("warehouse_id = ?")
            params.append(int(warehouse_id))

        if article:
            where.append("article = ?")
            params.append(normalize_article(article))

        if order_id is not None:
            where.append("order_id = ?")
            params.append(int(order_id))

        if movement_type:
            where.append("movement_type = ?")
            params.append(str(movement_type).strip())

        where_sql = ("WHERE " + " AND ".join(where)) if where else ""

        with closing(self._connect_read()) as conn:
            total_row = conn.execute(
                f"""
                SELECT COUNT(*) AS c
                FROM core_stock_movements
                {where_sql}
                """,
                params,
            ).fetchone()

            total = int(total_row["c"] if total_row else 0)
            pages = max(1, math.ceil(total / per_page)) if total else 1

            if page > pages:
                page = pages

            offset = (page - 1) * per_page

            rows = conn.execute(
                f"""
                SELECT *
                FROM core_stock_movements
                {where_sql}
                ORDER BY id DESC
                LIMIT ? OFFSET ?
                """,
                [*params, per_page, offset],
            ).fetchall()

            return {
                "items": [dict(row) for row in rows],
                "total": total,
                "page": page,
                "pages": pages,
                "per_page": per_page,
            }

    def rebuild_balances(self, now: datetime) -> int:
        """
        Полностью пересобирает проекцию остатков из движений и резервов.
        """
        now_iso = now.isoformat()

        on_hand_expr = self._on_hand_case_sql()

        with self._tx() as conn:
            conn.execute("DELETE FROM core_stock_balances")

            cur = conn.execute(
                f"""
                INSERT INTO core_stock_balances (
                    warehouse_id,
                    article,
                    part_name,
                    qty_on_hand,
                    qty_reserved,
                    qty_available,
                    last_movement_id,
                    updated_at
                )
                SELECT
                    ma.warehouse_id,
                    ma.article,
                    (
                        SELECT m2.part_name
                        FROM core_stock_movements m2
                        WHERE m2.warehouse_id = ma.warehouse_id
                          AND m2.article = ma.article
                          AND m2.part_name IS NOT NULL
                          AND m2.part_name <> ''
                        ORDER BY m2.id DESC
                        LIMIT 1
                    ),
                    ma.on_hand,
                    COALESCE(ra.reserved, 0),
                    ma.on_hand - COALESCE(ra.reserved, 0),
                    ma.last_movement_id,
                    ?
                FROM (
                    SELECT
                        warehouse_id,
                        article,
                        {on_hand_expr} AS on_hand,
                        MAX(id) AS last_movement_id
                    FROM core_stock_movements
                    GROUP BY warehouse_id, article
                ) ma
                LEFT JOIN (
                    SELECT
                        warehouse_id,
                        article,
                        SUM(quantity) AS reserved
                    FROM core_stock_reservations
                    WHERE status = ?
                    GROUP BY warehouse_id, article
                ) ra
                    ON ra.warehouse_id = ma.warehouse_id
                   AND ra.article = ma.article
                """,
                (now_iso, ReservationStatus.RESERVED),
            )

            return int(cur.rowcount or 0)

    def status_counts(self) -> dict[str, int]:
        with closing(self._connect_read()) as conn:
            row = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM core_warehouses) AS warehouses,
                    (SELECT COUNT(*) FROM core_stock_movements) AS movements,
                    (SELECT COUNT(*) FROM core_stock_balances) AS balances,
                    (SELECT COUNT(*) FROM core_stock_reservations) AS reservations,
                    (
                        SELECT COUNT(*)
                        FROM core_stock_reservations
                        WHERE status = ?
                    ) AS active_reservations
                """,
                (ReservationStatus.RESERVED,),
            ).fetchone()

            result = {
                "warehouses": int(row["warehouses"] or 0),
                "movements": int(row["movements"] or 0),
                "balances": int(row["balances"] or 0),
                "reservations": int(row["reservations"] or 0),
                "active_reservations": int(row["active_reservations"] or 0),
            }

            parts_exists = conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type='table' AND name='parts'
                """
            ).fetchone()

            if parts_exists:
                try:
                    legacy_row = conn.execute("SELECT COUNT(*) AS c FROM parts").fetchone()
                    result["legacy_parts"] = int(legacy_row["c"] if legacy_row else 0)
                except Exception:
                    result["legacy_parts"] = 0
            else:
                result["legacy_parts"] = 0

            return result

    # ------------------------------------------------------------------------
    # Legacy parts import helpers
    # ------------------------------------------------------------------------

    def legacy_parts_table_exists(self) -> bool:
        with closing(self._connect_read()) as conn:
            row = conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type='table' AND name='parts'
                """
            ).fetchone()
            return row is not None

    @staticmethod
    def _legacy_parts_meta(conn: sqlite3.Connection) -> dict[str, str | None] | None:
        exists = conn.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type='table' AND name='parts'
            """
        ).fetchone()

        if not exists:
            return None

        cols_rows = conn.execute("PRAGMA table_info(parts)").fetchall()
        cols = {str(row[1]) for row in cols_rows}
        lower_map = {c.lower(): c for c in cols}

        def pick(candidates: list[str]) -> str | None:
            for cand in candidates:
                if cand in lower_map:
                    return lower_map[cand]
            return None

        article_col = pick(["article", "artikul", "артикул", "sku", "code"])
        if not article_col:
            return None

        return {
            "article": article_col,
            "name": pick(["name", "title", "description", "название", "наименование"]),
            "stock": pick(["stock", "qty", "quantity", "остаток", "balance", "remain"]),
            "cost": pick(["cost", "себестоимость", "purchase_price", "cost_price"]),
            "price": pick(["price", "цена", "sell_price", "retail_price"]),
            "category": pick(["category", "part_category", "категория"]),
            "model": pick(["model", "модель"]),
        }

    @staticmethod
    def _legacy_parts_select_sql(meta: dict[str, str | None]) -> str:
        parts: list[str] = [f'"{meta["article"]}" AS article']

        for alias in ("name", "stock", "cost", "price", "category", "model"):
            col = meta.get(alias)
            if col:
                parts.append(f'"{col}" AS {alias}')
            else:
                parts.append(f"NULL AS {alias}")

        return ", ".join(parts)

    def list_used_articles_from_core_orders(
        self,
        limit: int | None = None,
    ) -> list[str]:
        """
        Возвращает уникальные артикулы из core_order_parts.

        Используются для точечного импорта только тех запчастей,
        которые реально участвуют в заказах.
        """
        sql = """
            SELECT DISTINCT TRIM(article) AS article
            FROM core_order_parts
            WHERE article IS NOT NULL
              AND TRIM(article) <> ''
            ORDER BY article ASC
        """

        params: list[Any] = []

        if limit is not None:
            sql += " LIMIT ?"
            params.append(max(1, int(limit)))

        with closing(self._connect_read()) as conn:
            rows = conn.execute(sql, params).fetchall()
            return [
                normalize_article(row["article"])
                for row in rows
                if normalize_article(row["article"])
            ]

    def fetch_legacy_parts(
        self,
        limit: int | None = None,
        include_zero: bool = True,
        min_stock: float = 0.0,
        articles: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Читает старую таблицу parts, безопасно определяя колонки.

        Параметры:
        - limit: максимум строк;
        - include_zero: включать ли строки с stock=0 / NULL;
        - min_stock: минимальный остаток для включения;
        - articles: если задан, читает только эти артикулы.
        """
        if limit is not None and limit <= 0:
            return []

        min_stock = max(0.0, _to_float(min_stock, 0.0))

        with closing(self._connect_read()) as conn:
            meta = self._legacy_parts_meta(conn)
            if not meta:
                return []

            stock_col = meta.get("stock")
            article_col = meta["article"]
            select_sql = self._legacy_parts_select_sql(meta)

            # Если не включаем нули и колонки stock нет — считать, что остатков нет.
            if not include_zero and not stock_col:
                return []

            results: list[dict[str, Any]] = []

            if articles is not None:
                unique = _unique_articles(articles)
                if not unique:
                    return []

                for chunk in _chunks(unique, CHUNK_SIZE):
                    placeholders = ",".join("?" for _ in chunk)

                    where = [f'"{article_col}" IN ({placeholders})']
                    params: list[Any] = list(chunk)

                    if stock_col:
                        if not include_zero:
                            where.append(f'COALESCE("{stock_col}", 0) > 0')

                        if min_stock > 0:
                            where.append(f'COALESCE("{stock_col}", 0) >= ?')
                            params.append(min_stock)

                    sql = f"""
                        SELECT {select_sql}
                        FROM parts
                        WHERE {' AND '.join(where)}
                        ORDER BY "{article_col}" ASC
                    """

                    query_params = params[:]

                    if limit is not None:
                        remaining = limit - len(results)
                        if remaining <= 0:
                            break

                        sql += " LIMIT ?"
                        query_params.append(remaining)

                    rows = conn.execute(sql, query_params).fetchall()
                    results.extend(dict(row) for row in rows)

                return results

            where = []
            params = []

            if stock_col:
                if not include_zero:
                    where.append(f'COALESCE("{stock_col}", 0) > 0')

                if min_stock > 0:
                    where.append(f'COALESCE("{stock_col}", 0) >= ?')
                    params.append(min_stock)

            sql = f"""
                SELECT {select_sql}
                FROM parts
            """

            if where:
                sql += " WHERE " + " AND ".join(where)

            sql += f' ORDER BY "{article_col}" ASC'

            query_params = params[:]

            if limit is not None:
                sql += " LIMIT ?"
                query_params.append(max(1, int(limit)))

            rows = conn.execute(sql, query_params).fetchall()
            return [dict(row) for row in rows]