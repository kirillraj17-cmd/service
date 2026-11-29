from __future__ import annotations

from typing import Any


# ============================================================================
# Small safe helpers for legacy -> core synchronization.
#
# These helpers are intentionally defensive:
# - never raise exceptions to caller;
# - work even if variable names differ;
# - read booking from db.repo when possible;
# - call core hooks safely;
# - after successful order status sync, safely trigger stock integration.
# ============================================================================


def _to_int(value: Any) -> int | None:
    try:
        if value is None:
            return None
        return int(value)
    except Exception:
        return None


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except Exception:
        return default


def get_booking_id(*candidates: Any) -> int | None:
    """
    Пытается достать booking_id из разных возможных переменных/объектов.

    Принимает:
    - int;
    - str;
    - dict с ключами id/booking_id/bid;
    - объект с атрибутом id/booking_id.
    """
    for cand in candidates:
        if cand is None:
            continue

        # dict-like
        try:
            if isinstance(cand, dict):
                for key in ("id", "booking_id", "bid", "order_id"):
                    value = _to_int(cand.get(key))
                    if value is not None:
                        return value
        except Exception:
            pass

        # direct int/str
        value = _to_int(cand)
        if value is not None:
            return value

        # object with attributes
        try:
            for attr in ("id", "booking_id", "bid"):
                value = _to_int(getattr(cand, attr, None))
                if value is not None:
                    return value
        except Exception:
            pass

    return None


def get_actor_id_from_upd(upd: Any) -> int | None:
    """
    Безопасно достаёт user_id из MAX update.

    Поддерживает типичные варианты:
    - upd.callback.user.id
    - upd.message.from_user.id
    - upd.from_user.id
    """
    try:
        callback = getattr(upd, "callback", None)
        if callback is not None:
            user = getattr(callback, "user", None)
            uid = _to_int(getattr(user, "id", None))
            if uid is not None:
                return uid

        message = getattr(upd, "message", None)
        if message is not None:
            from_user = getattr(message, "from_user", None)
            if from_user is None:
                from_user = getattr(message, "from", None)

            uid = _to_int(getattr(from_user, "id", None))
            if uid is not None:
                return uid

        from_user = getattr(upd, "from_user", None)
        uid = _to_int(getattr(from_user, "id", None))
        if uid is not None:
            return uid

    except Exception:
        pass

    return None


def _get_booking(booking_id: int) -> dict[str, Any] | None:
    """
    Читает booking через старый db.repo, если возможно.
    """
    try:
        from db import repo  # type: ignore

        fn = getattr(repo, "get_booking", None)
        if callable(fn):
            booking = fn(int(booking_id))
            if isinstance(booking, dict):
                return booking
    except Exception:
        pass

    return None


# ============================================================================
# Safe stock integration helper.
# ============================================================================


def _sync_stock_for_order(
    order: dict[str, Any] | None,
    actor_type: str = "system",
    actor_id: int | None = None,
    channel: str = "stock_integration",
) -> dict[str, Any] | None:
    """
    Безопасно запускает складскую интеграцию для core-заказа.

    Никогда не бросает исключений наружу.
    """
    try:
        if not order:
            return None

        order_id = _to_int(order.get("id"))
        if order_id is None or order_id <= 0:
            return None

        from core.application.services.order_stock_integration_service import (
            OrderStockIntegrationService,
        )

        service = OrderStockIntegrationService()
        return service.sync_order(
            order_id=order_id,
            dry_run=False,
            actor_type=actor_type or "system",
            actor_id=actor_id,
            channel=channel or "stock_integration",
        )
    except Exception:
        return None


# ============================================================================
# Public sync helpers
# ============================================================================


def sync_created(
    booking_id: Any,
    actor_type: str = "system",
    actor_id: int | None = None,
    channel: str = "legacy",
) -> dict[str, Any] | None:
    """
    Синхронизирует создание booking -> core_order.
    После успешного создания безопасно запускает складскую интеграцию.
    """
    try:
        bid = get_booking_id(booking_id)
        if bid is None:
            return None

        booking = _get_booking(bid)
        if not booking:
            return None

        from core.infrastructure.adapters.legacy_sync_hook import (
            hook_booking_created,
        )

        order = hook_booking_created(
            booking,
            actor_type=actor_type,
            actor_id=actor_id,
            channel=channel,
        )

        if order:
            _sync_stock_for_order(
                order,
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
            )

        return order
    except Exception:
        return None


def sync_status(
    booking_id: Any,
    action: str,
    actor_type: str = "system",
    actor_id: int | None = None,
    channel: str = "legacy",
    comment: str | None = None,
) -> dict[str, Any] | None:
    """
    Синхронизирует статусное действие:
    - confirm
    - start
    - complete
    - cancel

    После успешного перехода безопасно запускает складскую интеграцию.
    """
    try:
        bid = get_booking_id(booking_id)
        if bid is None:
            return None

        action = str(action or "").strip().lower()

        from core.infrastructure.adapters.legacy_sync_hook import (
            hook_booking_cancelled,
            hook_booking_completed,
            hook_booking_confirmed,
            hook_booking_started,
        )

        order = None

        if action == "confirm":
            order = hook_booking_confirmed(
                bid,
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
                comment=comment,
            )

        elif action == "start":
            order = hook_booking_started(
                bid,
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
                comment=comment,
            )

        elif action == "complete":
            order = hook_booking_completed(
                bid,
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
                comment=comment,
            )

        elif action == "cancel":
            order = hook_booking_cancelled(
                bid,
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
                comment=comment,
            )

        if order:
            _sync_stock_for_order(
                order,
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
            )

        return order
    except Exception:
        return None


def sync_updated(
    booking_id: Any,
    actor_type: str = "system",
    actor_id: int | None = None,
    channel: str = "legacy",
) -> dict[str, Any] | None:
    """
    Синхронизирует обычные поля booking -> core_order.
    Не меняет статус.
    """
    try:
        bid = get_booking_id(booking_id)
        if bid is None:
            return None

        booking = _get_booking(bid)
        if not booking:
            return None

        from core.infrastructure.adapters.legacy_sync_hook import (
            hook_booking_updated,
        )

        return hook_booking_updated(
            bid,
            booking,
            actor_type=actor_type,
            actor_id=actor_id,
            channel=channel,
        )
    except Exception:
        return None


def sync_master_assigned(
    booking_id: Any,
    actor_type: str = "system",
    actor_id: int | None = None,
    channel: str = "legacy",
) -> dict[str, Any] | None:
    """
    Синхронизирует назначение мастера.
    Читает актуальный booking и берёт master_id/master_name из него.
    """
    try:
        bid = get_booking_id(booking_id)
        if bid is None:
            return None

        booking = _get_booking(bid)
        if not booking:
            return None

        master_id = _to_int(booking.get("master_id"))
        if master_id is None:
            return None

        master_name = booking.get("master_name")

        from core.infrastructure.adapters.legacy_sync_hook import (
            hook_master_assigned,
        )

        return hook_master_assigned(
            bid,
            master_id=master_id,
            master_name=master_name,
            actor_type=actor_type,
            actor_id=actor_id,
            channel=channel,
        )
    except Exception:
        return None


def sync_works_updated(
    booking_id: Any,
    actor_type: str = "system",
    actor_id: int | None = None,
    channel: str = "legacy",
) -> dict[str, Any] | None:
    """
    Синхронизирует работы/запчасти/цены/пробег.
    Читает актуальный booking.
    """
    try:
        bid = get_booking_id(booking_id)
        if bid is None:
            return None

        booking = _get_booking(bid)
        if not booking:
            return None

        from core.infrastructure.adapters.legacy_sync_hook import (
            hook_works_updated,
        )

        return hook_works_updated(
            bid,
            work_done=booking.get("work_done"),
            parts_used=booking.get("parts_used"),
            price_service=_to_float(booking.get("price_service")),
            price_parts=_to_float(booking.get("price_parts")),
            mileage=_to_int(booking.get("mileage")),
            actor_type=actor_type,
            actor_id=actor_id,
            channel=channel,
        )
    except Exception:
        return None