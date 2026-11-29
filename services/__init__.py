"""Пакет services — бизнес-логика приложения.

Слой между UI (handlers/) и данными (db/).
Здесь описаны правила работы: как создаётся запись, как считаются цены,
как отправляются уведомления.

Re-export для обратной совместимости:
    from handlers import reminders   →   from services import reminder_service as reminders
"""
from services.notification_service import (
    notify, notify_managers, notify_owner,
    btn_open_booking,
)
from services.booking_service import (
    create_client_booking,
    reschedule_booking,
    cancel_booking,
    confirm_booking,
    start_booking_work,
    complete_booking_work,
)
from services.pricing_service import (
    calculate_work_price,
    calculate_booking_total,
    service_price,
)
from services import reminder_service

__all__ = [
    "notify", "notify_managers", "notify_owner", "btn_open_booking",
    "create_client_booking", "reschedule_booking", "cancel_booking",
    "confirm_booking", "start_booking_work", "complete_booking_work",
    "calculate_work_price", "calculate_booking_total", "service_price",
    "reminder_service",
]
