from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import closing
from datetime import datetime
from typing import Any

from core.application.commands import (
    CancelOrderCommand,
    CompleteOrderCommand,
    ConfirmOrderCommand,
    CreateOrderCommand,
    StartOrderCommand,
)
from core.application.services.order_service import OrderService
from core.domain.legacy_mapping import map_legacy_status
from core.infrastructure.adapters.system_clock import SystemClock
from core.infrastructure.repositories.sqlite_order_repository import (
    SqliteOrderRepository,
)
from core.infrastructure.sqlite_common import connect_readonly, resolve_db_path

logger = logging.getLogger(__name__)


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


def _scheduled_at(booking: dict[str, Any]) -> str | None:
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


def _normalize_dt(value: Any, fallback: str) -> str:
    if value is None:
        return fallback
    raw = str(value).strip()
    if not raw:
        return fallback
    if " " in raw and "T" not in raw:
        raw = raw.replace(" ", "T", 1)
    return raw


class OrderSyncService:
    """
    Сервис двусторонней синхронизации legacy bookings <-> core_orders.

    Использует OrderService для создания и переходов статусов.
    Использует прямой SQL для обновления произвольных полей.

    Все методы безопасны: не бросают исключений наружу.
    """

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or resolve_db_path()
        self.order_repo = SqliteOrderRepository(self.db_path)
        self.order_service = OrderService(
            repository=self.order_repo,
            clock=SystemClock(),
        )
        self.clock = SystemClock()

    # ------------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------------

    def _connect_write(self) -> sqlite3.Connection:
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

    def _find_order_by_booking_id(self, booking_id: int) -> dict[str, Any] | None:
        with closing(connect_readonly(self.db_path)) as conn:
            row = conn.execute(
                "SELECT * FROM core_orders WHERE booking_id = ?",
                (booking_id,),
            ).fetchone()
            return dict(row) if row else None

    def _update_fields(
        self,
        order_id: int,
        fields: dict[str, Any],
        event_type: str,
        event_payload: dict[str, Any],
        audit_action: str,
        audit_details: dict[str, Any],
        actor_type: str,
        actor_id: int | None,
        channel: str | None,
        now: datetime,
    ) -> bool:
        """
        Атомарно обновляет поля core_order, пишет событие и аудит.
        Возвращает True при успехе, False при ошибке.
        """
        if not fields:
            return True

        now_iso = now.isoformat()
        set_parts = []
        params: list[Any] = []

        allowed = {
            "service_type",
            "scheduled_at",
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
            "completed_at",
            "ready_at",
            "delivered_at",
            "master_id",
            "warranty_until",
        }

        for key, value in fields.items():
            if key not in allowed:
                continue
            if isinstance(value, datetime):
                value = value.isoformat()
            set_parts.append(f"{key} = ?")
            params.append(value)

        if not set_parts:
            return True

        set_parts.append("updated_at = ?")
        params.append(now_iso)
        set_parts.append("version = version + 1")

        params.append(order_id)

        sql = f"UPDATE core_orders SET {', '.join(set_parts)} WHERE id = ?"

        try:
            conn = self._connect_write()
            try:
                conn.execute("BEGIN IMMEDIATE")

                cur = conn.execute(sql, params)
                if cur.rowcount == 0:
                    conn.execute("ROLLBACK")
                    return False

                payload = dict(event_payload or {})
                payload["order_id"] = order_id
                payload["updated_fields"] = list(fields.keys())

                conn.execute(
                    """
                    INSERT INTO core_domain_events (
                        event_type, aggregate_type, aggregate_id,
                        payload_json, actor_type, actor_id, channel, created_at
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

                details = dict(audit_details or {})
                details["order_id"] = order_id
                details["updated_fields"] = list(fields.keys())

                conn.execute(
                    """
                    INSERT INTO core_audit_events (
                        actor_type, actor_id, actor_name,
                        action, entity_type, entity_id,
                        old_json, new_json, details, channel, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        actor_type,
                        actor_id,
                        None,
                        audit_action,
                        "order",
                        order_id,
                        None,
                        _json({k: fields[k] for k in fields if k in allowed}),
                        _json(details),
                        channel,
                        now_iso,
                    ),
                )

                conn.execute("COMMIT")
                return True
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            finally:
                conn.close()
        except Exception as e:
            logger.error(f"[order_sync] _update_fields error: {e}", exc_info=True)
            return False

    # ------------------------------------------------------------------------
    # Public sync methods
    # ------------------------------------------------------------------------

    def sync_booking_created(
        self,
        booking: dict[str, Any],
        actor_type: str = "system",
        actor_id: int | None = None,
        channel: str | None = "legacy",
    ) -> dict[str, Any] | None:
        """
        Создаёт core_order из legacy booking.
        Если заказ уже существует — обновляет поля.
        Возвращает dict заказа или None при ошибке.
        """
        try:
            booking_id = _int_or_none(booking.get("id"))
            if booking_id is None or booking_id <= 0:
                logger.warning(f"[order_sync] created: invalid booking_id={booking.get('id')}")
                return None

            existing = self._find_order_by_booking_id(booking_id)

            if existing:
                # Обновляем поля на случай, если booking изменился до синхронизации
                fields = self._booking_to_fields(booking)
                now = self.clock.now()
                self._update_fields(
                    order_id=int(existing["id"]),
                    fields=fields,
                    event_type="order.fields_updated",
                    event_payload={"source": "legacy_sync_created_update"},
                    audit_action="order.fields_updated",
                    audit_details={"source": "legacy_sync_created_update"},
                    actor_type=actor_type,
                    actor_id=actor_id,
                    channel=channel,
                    now=now,
                )
                return self._find_order_by_booking_id(booking_id)

            status = map_legacy_status(booking.get("status"))
            price_service = _float(booking.get("price_service"))
            price_parts = _float(booking.get("price_parts"))
            total = price_service + price_parts

            cmd = CreateOrderCommand(
                booking_id=booking_id,
                service_type=booking.get("service_type"),
                scheduled_at=_scheduled_at(booking),
                status=status,
                master_id=_int_or_none(booking.get("master_id")),
                mileage=_int_or_none(booking.get("mileage")),
                work_done_text=booking.get("work_done"),
                parts_used_text=booking.get("parts_used"),
                manager_comment=booking.get("manager_comment"),
                notes=booking.get("comment"),
                total_amount=total,
                paid_amount=0.0,
                currency="RUB",
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
            )

            result = self.order_service.create_order(cmd)

            if result.ok and result.value:
                order = result.value

                # Если статус completed — проставляем completed_at
                if status == "completed":
                    completed_at_raw = booking.get("completed_at")
                    if completed_at_raw:
                        now = self.clock.now()
                        self._update_fields(
                            order_id=int(order["id"]),
                            fields={"completed_at": _normalize_dt(completed_at_raw, now.isoformat())},
                            event_type="order.completed_at_set",
                            event_payload={"source": "legacy_sync_created"},
                            audit_action="order.completed_at_set",
                            audit_details={"source": "legacy_sync_created"},
                            actor_type=actor_type,
                            actor_id=actor_id,
                            channel=channel,
                            now=now,
                        )
                        order = self._find_order_by_booking_id(booking_id) or order

                return order

            logger.warning(
                f"[order_sync] create_order failed for booking_id={booking_id}: "
                f"{result.error}"
            )
            return None

        except Exception as e:
            logger.error(f"[order_sync] sync_booking_created error: {e}", exc_info=True)
            return None

    def sync_booking_confirmed(
        self,
        booking_id: int,
        actor_type: str = "system",
        actor_id: int | None = None,
        channel: str | None = "legacy",
        comment: str | None = None,
    ) -> dict[str, Any] | None:
        return self._transition_by_booking_id(
            booking_id, "confirm", actor_type, actor_id, channel, comment
        )

    def sync_booking_started(
        self,
        booking_id: int,
        actor_type: str = "system",
        actor_id: int | None = None,
        channel: str | None = "legacy",
        comment: str | None = None,
    ) -> dict[str, Any] | None:
        return self._transition_by_booking_id(
            booking_id, "start", actor_type, actor_id, channel, comment
        )

    def sync_booking_completed(
        self,
        booking_id: int,
        actor_type: str = "system",
        actor_id: int | None = None,
        channel: str | None = "legacy",
        comment: str | None = None,
    ) -> dict[str, Any] | None:
        return self._transition_by_booking_id(
            booking_id, "complete", actor_type, actor_id, channel, comment
        )

    def sync_booking_cancelled(
        self,
        booking_id: int,
        actor_type: str = "system",
        actor_id: int | None = None,
        channel: str | None = "legacy",
        comment: str | None = None,
    ) -> dict[str, Any] | None:
        return self._transition_by_booking_id(
            booking_id, "cancel", actor_type, actor_id, channel, comment
        )

    def _transition_by_booking_id(
        self,
        booking_id: int,
        action: str,
        actor_type: str,
        actor_id: int | None,
        channel: str | None,
        comment: str | None,
    ) -> dict[str, Any] | None:
        try:
            order = self._find_order_by_booking_id(booking_id)
            if not order:
                # Заказ ещё не синхронизирован — пропускаем
                logger.debug(
                    f"[order_sync] {action}: no core_order for booking_id={booking_id}, skip"
                )
                return None

            order_id = int(order["id"])
            cmd_cls = {
                "confirm": ConfirmOrderCommand,
                "start": StartOrderCommand,
                "complete": CompleteOrderCommand,
                "cancel": CancelOrderCommand,
            }.get(action)

            if cmd_cls is None:
                logger.warning(f"[order_sync] unknown action: {action}")
                return None

            cmd = cmd_cls(
                order_id=order_id,
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
                comment=comment,
            )

            method = getattr(self.order_service, action)
            result = method(cmd)

            if result.ok and result.value:
                return result.value

            logger.warning(
                f"[order_sync] {action} failed for booking_id={booking_id}: {result.error}"
            )
            return None

        except Exception as e:
            logger.error(f"[order_sync] {action} error for booking_id={booking_id}: {e}", exc_info=True)
            return None

    def sync_booking_updated(
        self,
        booking_id: int,
        data: dict[str, Any],
        actor_type: str = "system",
        actor_id: int | None = None,
        channel: str | None = "legacy",
    ) -> dict[str, Any] | None:
        """
        Обновляет не-статусные поля core_order из данных booking.
        Статусы синхронизируются через отдельные хуки.
        """
        try:
            order = self._find_order_by_booking_id(booking_id)
            if not order:
                logger.debug(
                    f"[order_sync] updated: no core_order for booking_id={booking_id}, skip"
                )
                return None

            fields = self._booking_to_fields(data, partial=True)

            # Пересчёт total_amount
            ps = _float(data.get("price_service"))
            pp = _float(data.get("price_parts"))
            if ps or pp or "price_service" in data or "price_parts" in data:
                fields["total_amount"] = ps + pp
                paid = _float(order.get("paid_amount"))
                fields["debt_amount"] = max(0.0, ps + pp - paid)

            if not fields:
                return order

            now = self.clock.now()
            ok = self._update_fields(
                order_id=int(order["id"]),
                fields=fields,
                event_type="order.fields_updated",
                event_payload={"source": "legacy_sync_updated", "booking_id": booking_id},
                audit_action="order.fields_updated",
                audit_details={"source": "legacy_sync_updated", "booking_id": booking_id},
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
                now=now,
            )

            if ok:
                return self._find_order_by_booking_id(booking_id)
            return None

        except Exception as e:
            logger.error(f"[order_sync] sync_booking_updated error: {e}", exc_info=True)
            return None

    def sync_master_assigned(
        self,
        booking_id: int,
        master_id: int | None,
        master_name: str | None = None,
        actor_type: str = "system",
        actor_id: int | None = None,
        channel: str | None = "legacy",
    ) -> dict[str, Any] | None:
        try:
            order = self._find_order_by_booking_id(booking_id)
            if not order:
                logger.debug(
                    f"[order_sync] master: no core_order for booking_id={booking_id}, skip"
                )
                return None

            fields = {"master_id": master_id}
            now = self.clock.now()

            ok = self._update_fields(
                order_id=int(order["id"]),
                fields=fields,
                event_type="order.master_assigned",
                event_payload={
                    "source": "legacy_sync_master",
                    "booking_id": booking_id,
                    "master_id": master_id,
                    "master_name": master_name,
                },
                audit_action="order.master_assigned",
                audit_details={
                    "source": "legacy_sync_master",
                    "booking_id": booking_id,
                    "master_id": master_id,
                    "master_name": master_name,
                },
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
                now=now,
            )

            if ok:
                return self._find_order_by_booking_id(booking_id)
            return None

        except Exception as e:
            logger.error(f"[order_sync] sync_master_assigned error: {e}", exc_info=True)
            return None

    def sync_works_updated(
        self,
        booking_id: int,
        work_done: str | None,
        parts_used: str | None,
        price_service: float,
        price_parts: float,
        mileage: int | None = None,
        actor_type: str = "system",
        actor_id: int | None = None,
        channel: str | None = "legacy",
    ) -> dict[str, Any] | None:
        try:
            order = self._find_order_by_booking_id(booking_id)
            if not order:
                logger.debug(
                    f"[order_sync] works: no core_order for booking_id={booking_id}, skip"
                )
                return None

            total = _float(price_service) + _float(price_parts)
            paid = _float(order.get("paid_amount"))

            fields: dict[str, Any] = {
                "work_done_text": work_done,
                "parts_used_text": parts_used,
                "total_amount": total,
                "debt_amount": max(0.0, total - paid),
            }

            if mileage is not None:
                fields["mileage"] = mileage

            now = self.clock.now()
            ok = self._update_fields(
                order_id=int(order["id"]),
                fields=fields,
                event_type="order.works_updated",
                event_payload={
                    "source": "legacy_sync_works",
                    "booking_id": booking_id,
                    "price_service": price_service,
                    "price_parts": price_parts,
                    "total": total,
                },
                audit_action="order.works_updated",
                audit_details={
                    "source": "legacy_sync_works",
                    "booking_id": booking_id,
                },
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
                now=now,
            )

            if ok:
                return self._find_order_by_booking_id(booking_id)
            return None

        except Exception as e:
            logger.error(f"[order_sync] sync_works_updated error: {e}", exc_info=True)
            return None

    # ------------------------------------------------------------------------
    # Mapping helpers
    # ------------------------------------------------------------------------

    @staticmethod
    def _booking_to_fields(booking: dict[str, Any], partial: bool = False) -> dict[str, Any]:
        """
        Маппит поля booking в поля core_order.
        Если partial=True — включает только те поля, которые есть в dict.
        """
        fields: dict[str, Any] = {}

        mapping = {
            "service_type": "service_type",
            "comment": "notes",
            "manager_comment": "manager_comment",
            "work_done": "work_done_text",
            "parts_used": "parts_used_text",
            "mileage": "mileage",
        }

        for src, dst in mapping.items():
            if partial and src not in booking:
                continue
            if src in booking:
                fields[dst] = booking[src]

        # scheduled_at из booking_date + booking_time
        if not partial or ("booking_date" in booking or "booking_time" in booking):
            sa = _scheduled_at(booking)
            if sa:
                fields["scheduled_at"] = sa

        # completed_at
        if not partial or "completed_at" in booking:
            ca = booking.get("completed_at")
            if ca:
                fields["completed_at"] = _normalize_dt(ca, "")

        return fields