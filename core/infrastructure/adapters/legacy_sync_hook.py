from __future__ import annotations

import logging
import threading
from typing import Any

logger = logging.getLogger(__name__)

_service: Any = None
_lock = threading.Lock()


def _get_service():
    """
    Ленивая инициализация OrderSyncService.
    Потокобезопасно.
    """
    global _service
    if _service is None:
        with _lock:
            if _service is None:
                from core.application.services.order_sync_service import OrderSyncService
                _service = OrderSyncService()
                logger.info("[legacy_sync_hook] OrderSyncService инициализирован")
    return _service


def reset_service() -> None:
    """
    Сбрасывает singleton. Используется в тестах.
    """
    global _service
    with _lock:
        _service = None


# ============================================================================
# Хуки
#
# Каждый хук:
# 1. Ловит ВСЕ исключения.
# 2. Логирует ошибку.
# 3. Никогда не роняет вызывающий код.
# 4. Возвращает результат синхронизации или None.
# ============================================================================


def hook_booking_created(
    booking: dict[str, Any],
    actor_type: str = "system",
    actor_id: int | None = None,
    channel: str | None = "legacy",
) -> dict[str, Any] | None:
    try:
        return _get_service().sync_booking_created(booking, actor_type, actor_id, channel)
    except Exception as e:
        logger.error(f"[legacy_sync_hook] booking_created error: {e}", exc_info=True)
        return None


def hook_booking_confirmed(
    booking_id: int,
    actor_type: str = "system",
    actor_id: int | None = None,
    channel: str | None = "legacy",
    comment: str | None = None,
) -> dict[str, Any] | None:
    try:
        return _get_service().sync_booking_confirmed(
            booking_id, actor_type, actor_id, channel, comment
        )
    except Exception as e:
        logger.error(f"[legacy_sync_hook] booking_confirmed error: {e}", exc_info=True)
        return None


def hook_booking_started(
    booking_id: int,
    actor_type: str = "system",
    actor_id: int | None = None,
    channel: str | None = "legacy",
    comment: str | None = None,
) -> dict[str, Any] | None:
    try:
        return _get_service().sync_booking_started(
            booking_id, actor_type, actor_id, channel, comment
        )
    except Exception as e:
        logger.error(f"[legacy_sync_hook] booking_started error: {e}", exc_info=True)
        return None


def hook_booking_completed(
    booking_id: int,
    actor_type: str = "system",
    actor_id: int | None = None,
    channel: str | None = "legacy",
    comment: str | None = None,
) -> dict[str, Any] | None:
    try:
        return _get_service().sync_booking_completed(
            booking_id, actor_type, actor_id, channel, comment
        )
    except Exception as e:
        logger.error(f"[legacy_sync_hook] booking_completed error: {e}", exc_info=True)
        return None


def hook_booking_cancelled(
    booking_id: int,
    actor_type: str = "system",
    actor_id: int | None = None,
    channel: str | None = "legacy",
    comment: str | None = None,
) -> dict[str, Any] | None:
    try:
        return _get_service().sync_booking_cancelled(
            booking_id, actor_type, actor_id, channel, comment
        )
    except Exception as e:
        logger.error(f"[legacy_sync_hook] booking_cancelled error: {e}", exc_info=True)
        return None


def hook_booking_updated(
    booking_id: int,
    data: dict[str, Any],
    actor_type: str = "system",
    actor_id: int | None = None,
    channel: str | None = "legacy",
) -> dict[str, Any] | None:
    try:
        return _get_service().sync_booking_updated(
            booking_id, data, actor_type, actor_id, channel
        )
    except Exception as e:
        logger.error(f"[legacy_sync_hook] booking_updated error: {e}", exc_info=True)
        return None


def hook_master_assigned(
    booking_id: int,
    master_id: int | None,
    master_name: str | None = None,
    actor_type: str = "system",
    actor_id: int | None = None,
    channel: str | None = "legacy",
) -> dict[str, Any] | None:
    try:
        return _get_service().sync_master_assigned(
            booking_id, master_id, master_name, actor_type, actor_id, channel
        )
    except Exception as e:
        logger.error(f"[legacy_sync_hook] master_assigned error: {e}", exc_info=True)
        return None


def hook_works_updated(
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
        return _get_service().sync_works_updated(
            booking_id, work_done, parts_used,
            price_service, price_parts, mileage,
            actor_type, actor_id, channel,
        )
    except Exception as e:
        logger.error(f"[legacy_sync_hook] works_updated error: {e}", exc_info=True)
        return None