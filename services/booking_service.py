"""Сервис записей — бизнес-логика работы с записями."""
import logging
import sqlite3
from datetime import date, time
from db import bookings as bookings_repo
from db import clients as clients_repo
from utils.schedule import service_duration, available_times

logger = logging.getLogger(__name__)


class BookingError(Exception):
    pass


class SlotBusyError(BookingError):
    pass


class PastTimeError(BookingError):
    pass


class NotFoundError(BookingError):
    pass


class AccessDeniedError(BookingError):
    pass


def create_client_booking(
    user_id: int, phone: str, full_name: str, vehicle_type: str,
    service_type: str, d: date, t: time, comment: str,
    chat_id: int | None = None, vehicle_model: str | None = None,
    vehicle_year: str | None = None, is_warranty: int = 0,
) -> int:
    from utils.validators import is_past
    duration = service_duration(service_type)

    if is_past(d, t):
        raise PastTimeError("Время уже прошло")

    if bookings_repo.slot_conflicts(d, t, duration):
        raise SlotBusyError("Слот уже занят")

    try:
        bid = bookings_repo.create_booking(
            user_id=user_id, phone=phone, full_name=full_name,
            vehicle_type=vehicle_type, service_type=service_type,
            d=d, t=t, duration_min=duration, comment=comment,
            vehicle_model=vehicle_model, vehicle_year=vehicle_year, is_warranty=is_warranty,
        )
    except sqlite3.IntegrityError as e:
        logger.exception(f"IntegrityError при создании записи: {e}")
        raise SlotBusyError("Слот занят (конкуренция)") from e

    clients_repo.upsert_client(
        phone=phone, full_name=full_name, vehicle_type=vehicle_type,
        user_id=user_id, chat_id=chat_id,
    )
    return bid


def reschedule_booking(booking_id: int, new_date: date, new_time: time, service_type: str) -> None:
    from utils.validators import is_past
    duration = service_duration(service_type)

    if is_past(new_date, new_time):
        raise PastTimeError("Новое время уже прошло")

    if bookings_repo.slot_conflicts(new_date, new_time, duration, exclude_id=booking_id):
        raise SlotBusyError("Новый слот уже занят")

    bookings_repo.reschedule(booking_id, new_date, new_time)


def cancel_booking(booking_id: int) -> dict:
    b = bookings_repo.get_booking(booking_id)
    if not b:
        raise NotFoundError(f"Запись #{booking_id} не найдена")
    bookings_repo.set_status(booking_id, "cancelled")
    return b


def confirm_booking(booking_id: int) -> dict:
    b = bookings_repo.get_booking(booking_id)
    if not b:
        raise NotFoundError(f"Запись #{booking_id} не найдена")
    bookings_repo.set_status(booking_id, "approved")
    return b


def start_booking_work(booking_id: int) -> dict:
    b = bookings_repo.get_booking(booking_id)
    if not b:
        raise NotFoundError(f"Запись #{booking_id} не найдена")
    bookings_repo.set_status(booking_id, "in_progress")
    return b


def complete_booking_work(booking_id: int) -> dict:
    b = bookings_repo.get_booking(booking_id)
    if not b:
        raise NotFoundError(f"Запись #{booking_id} не найдена")
    bookings_repo.complete_booking(booking_id)
    return b


def check_master_access(user_id: int, booking_id: int) -> dict:
    b = bookings_repo.get_booking(booking_id)
    if not b:
        raise NotFoundError(f"Запись #{booking_id} не найдена")
    if b.get("master_id") != user_id:
        raise AccessDeniedError("Эта запись не назначена вам")
    return b


def available_slots_for_reschedule(booking_id: int, service_type: str, d: date):
    return available_times(d, service_type, exclude_id=booking_id)