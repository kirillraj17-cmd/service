from __future__ import annotations

from datetime import datetime
from typing import Any

from core.application.commands import (
    CancelOrderCommand,
    CompleteOrderCommand,
    ConfirmOrderCommand,
    CreateOrderCommand,
    OrderActionCommand,
    StartOrderCommand,
)
from core.domain.common import Error, Result
from core.domain.events import (
    ORDER_APPROVED,
    ORDER_CANCELLED,
    ORDER_COMPLETED,
    ORDER_CREATED,
    ORDER_STARTED,
)
from core.domain.order import OrderStatus, can_transition, normalize_status
from core.ports.clock import Clock
from core.ports.repositories import OrderRepository


def _as_str(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


class OrderService:
    """
    Минимальное ядро управления заказом.

    Ответственности:
    - создание заказа;
    - проверка допустимости переходов;
    - запись истории статусов;
    - запись доменных событий;
    - запись аудита;
    - идемпотентность повторных действий.
    """

    def __init__(self, repository: OrderRepository, clock: Clock) -> None:
        self.repo = repository
        self.clock = clock

    # ------------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------------

    def create_order(self, cmd: CreateOrderCommand) -> Result[dict[str, Any]]:
        now = self.clock.now()

        # Идемпотентность по booking_id:
        # если заказ для этой записи уже существует — возвращаем его.
        if cmd.booking_id is not None:
            try:
                existing = self.repo.get_order_by_booking_id(int(cmd.booking_id))
            except Exception as e:
                return Result.failure(Error("storage_error", str(e)))

            if existing:
                return Result.success(existing)

        status = normalize_status(cmd.status) or OrderStatus.DRAFT

        try:
            number = self.repo.generate_order_number(now)
        except Exception as e:
            return Result.failure(Error("storage_error", str(e)))

        total = _float(cmd.total_amount)
        paid = _float(cmd.paid_amount)
        debt = max(0.0, total - paid)

        fields: dict[str, Any] = {
            "number": number,
            "booking_id": cmd.booking_id,
            "lead_id": cmd.lead_id,
            "client_id": cmd.client_id,
            "vehicle_id": cmd.vehicle_id,
            "status": status.value,
            "service_type": cmd.service_type,
            "scheduled_at": _as_str(cmd.scheduled_at),

            "master_id": cmd.master_id,
            "manager_id": cmd.manager_id,

            "mileage": cmd.mileage,
            "work_done_text": cmd.work_done_text,
            "parts_used_text": cmd.parts_used_text,
            "manager_comment": cmd.manager_comment,
            "notes": cmd.notes,

            "total_amount": total,
            "paid_amount": paid,
            "debt_amount": debt,
            "cost_amount": 0.0,
            "margin_amount": 0.0,
            "currency": cmd.currency or "RUB",

            "version": 1,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
        }

        # Если заказ сразу создаётся в каком-то активном статусе,
        # проставляем соответствующий timestamp.
        if status == OrderStatus.CONFIRMED:
            fields["accepted_at"] = now.isoformat()
        elif status == OrderStatus.APPROVED:
            fields["approved_at"] = now.isoformat()
        elif status == OrderStatus.IN_PROGRESS:
            fields["started_at"] = now.isoformat()
        elif status == OrderStatus.COMPLETED:
            fields["completed_at"] = now.isoformat()
            fields["ready_at"] = now.isoformat()
        elif status == OrderStatus.CANCELLED:
            fields["cancelled_at"] = now.isoformat()
            fields["cancel_reason"] = cmd.notes

        event_payload = {
            "booking_id": cmd.booking_id,
            "lead_id": cmd.lead_id,
            "client_id": cmd.client_id,
            "vehicle_id": cmd.vehicle_id,
            "service_type": cmd.service_type,
            "status": status.value,
            "number": number,
            "total_amount": total,
            "paid_amount": paid,
            "debt_amount": debt,
        }

        try:
            order_id = self.repo.create_order(
                fields=fields,
                event_payload=event_payload,
                actor_type=cmd.actor_type,
                actor_id=cmd.actor_id,
                channel=cmd.channel,
                now=now,
            )
        except Exception as e:
            return Result.failure(Error("storage_error", str(e)))

        order = self.repo.get_order(order_id)
        if not order:
            return Result.failure(Error("storage_error", "Заказ создан, но не прочитан"))

        return Result.success(order)

    # ------------------------------------------------------------------------
    # Transitions
    # ------------------------------------------------------------------------

    def confirm(self, cmd: ConfirmOrderCommand) -> Result[dict[str, Any]]:
        return self._transition(
            cmd=cmd,
            target=OrderStatus.APPROVED,
            event_type=ORDER_APPROVED,
            audit_action="order.approved",
        )

    def start(self, cmd: StartOrderCommand) -> Result[dict[str, Any]]:
        return self._transition(
            cmd=cmd,
            target=OrderStatus.IN_PROGRESS,
            event_type=ORDER_STARTED,
            audit_action="order.started",
        )

    def complete(self, cmd: CompleteOrderCommand) -> Result[dict[str, Any]]:
        return self._transition(
            cmd=cmd,
            target=OrderStatus.COMPLETED,
            event_type=ORDER_COMPLETED,
            audit_action="order.completed",
        )

    def cancel(self, cmd: CancelOrderCommand) -> Result[dict[str, Any]]:
        return self._transition(
            cmd=cmd,
            target=OrderStatus.CANCELLED,
            event_type=ORDER_CANCELLED,
            audit_action="order.cancelled",
        )

    def _transition(
        self,
        cmd: OrderActionCommand,
        target: OrderStatus,
        event_type: str,
        audit_action: str,
    ) -> Result[dict[str, Any]]:
        try:
            order = self.repo.get_order(int(cmd.order_id))
        except Exception as e:
            return Result.failure(Error("storage_error", str(e)))

        if not order:
            return Result.failure(
                Error(
                    "order_not_found",
                    "Заказ не найден",
                    {"order_id": cmd.order_id},
                )
            )

        current = normalize_status(order.get("status"))
        if current is None:
            return Result.failure(
                Error(
                    "invalid_status",
                    "Неизвестный статус заказа",
                    {"order_id": cmd.order_id, "status": order.get("status")},
                )
            )

        # Идемпотентность:
        # если заказ уже в целевом статусе — считаем операцию успешной.
        if current == target:
            return Result.success(order)

        if not can_transition(current.value, target.value):
            return Result.failure(
                Error(
                    "invalid_transition",
                    "Переход в этот статус запрещён",
                    {
                        "order_id": cmd.order_id,
                        "from_status": current.value,
                        "to_status": target.value,
                    },
                )
            )

        now = self.clock.now()

        event_payload = {
            "from_status": current.value,
            "to_status": target.value,
            "comment": cmd.comment,
        }

        audit_details = {
            "from_status": current.value,
            "to_status": target.value,
            "comment": cmd.comment,
        }

        try:
            updated = self.repo.transition_order(
                order_id=int(cmd.order_id),
                from_status=current.value,
                to_status=target.value,
                actor_type=cmd.actor_type,
                actor_id=cmd.actor_id,
                actor_name=cmd.actor_name,
                channel=cmd.channel,
                comment=cmd.comment,
                event_type=event_type,
                event_payload=event_payload,
                audit_action=audit_action,
                audit_details=audit_details,
                now=now,
            )
        except Exception as e:
            return Result.failure(Error("storage_error", str(e)))

        if updated is None:
            return Result.failure(
                Error(
                    "conflict",
                    "Заказ изменён параллельным процессом или статус уже не совпадает",
                    {
                        "order_id": cmd.order_id,
                        "expected_from_status": current.value,
                    },
                )
            )

        return Result.success(updated)