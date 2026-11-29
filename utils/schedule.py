"""Расписание и проверка доступности слотов."""
from datetime import datetime, time, timedelta
from config import (
    BOOKING_DAYS_AHEAD, SERVICE_DURATIONS, SERVICE_POSTS,
    TZ, WORK_DAYS, WORK_HOUR_END, WORK_SLOTS,
)
from db import bookings as bookings_repo


def service_duration(service):
    """Возвращает длительность услуги в минутах."""
    return SERVICE_DURATIONS.get(service, 60)


def available_dates():
    """Возвращает список доступных дат для записи."""
    today = datetime.now(TZ).date()
    return [
        today + timedelta(days=i)
        for i in range(BOOKING_DAYS_AHEAD)
        if (today + timedelta(days=i)).weekday() in WORK_DAYS
    ]


def _grid(day):
    """Возвращает список временных слотов для дня."""
    return [time(h, 0) for h in WORK_SLOTS]


def available_times(day, service, exclude_id=None):
    """Возвращает список доступных времён для записи."""
    duration = service_duration(service)
    now = datetime.now(TZ).replace(tzinfo=None)
    day_end = datetime.combine(day, time(WORK_HOUR_END, 0))
    busy = bookings_repo.busy_intervals(day)

    if exclude_id is not None:
        target = bookings_repo.get_booking(exclude_id)
        if target:
            from utils.validators import parse_time
            tt = parse_time(target["booking_time"])
            busy = [
                (t, d) for (t, d) in busy
                if not (t == tt and d == (target["duration_min"] or duration))
            ]

    result = []
    for start in _grid(day):
        start_dt = datetime.combine(day, start)
        end_dt = start_dt + timedelta(minutes=duration)
        if start_dt <= now:
            continue
        if end_dt > day_end:
            continue
        overlaps = 0
        for (b_start, b_dur) in busy:
            b_start_dt = datetime.combine(day, b_start)
            b_end_dt = b_start_dt + timedelta(minutes=b_dur)
            if start_dt < b_end_dt and b_start_dt < end_dt:
                overlaps += 1
        if overlaps < SERVICE_POSTS:
            result.append(start)
    return result


def day_status(day):
    """Возвращает статус дня: 'free', 'partial', 'full', 'off'."""
    if day.weekday() not in WORK_DAYS:
        return "off"
    busy = bookings_repo.busy_intervals(day)
    total_slots = len(WORK_SLOTS)
    free_slots = 0
    for h in WORK_SLOTS:
        slot_start = datetime.combine(day, time(h, 0))
        slot_end = slot_start + timedelta(minutes=60)
        overlaps = 0
        for (b_start, b_dur) in busy:
            bs = datetime.combine(day, b_start)
            be = bs + timedelta(minutes=b_dur)
            if slot_start < be and bs < slot_end:
                overlaps += 1
        if overlaps < SERVICE_POSTS:
            free_slots += 1
    if free_slots == 0:
        return "full"
    if free_slots == total_slots:
        return "free"
    return "partial"


def day_load(day):
    """Возвращает (free_slots, total_slots) для прогресс-бара."""
    if day.weekday() not in WORK_DAYS:
        return (0, 0)
    busy = bookings_repo.busy_intervals(day)
    total = len(WORK_SLOTS)
    free = 0
    for h in WORK_SLOTS:
        slot_start = datetime.combine(day, time(h, 0))
        slot_end = slot_start + timedelta(minutes=60)
        overlaps = 0
        for (b_start, b_dur) in busy:
            bs = datetime.combine(day, b_start)
            be = bs + timedelta(minutes=b_dur)
            if slot_start < be and bs < slot_end:
                overlaps += 1
        if overlaps < SERVICE_POSTS:
            free += 1
    return (free, total)


def day_status_icon(day):
    """Возвращает emoji-иконку для дня: 🟢 свободен, 🟡 частично, 🔴 занят, ⚫ выходной."""
    st = day_status(day)
    return {"free": "🟢", "partial": "🟡", "full": "🔴", "off": "⚫"}.get(st, "⚪")


def day_clickable(day, role):
    """Возвращает True если день можно кликнуть для создания записи (owner/manager)."""
    if day_status(day) == "off":
        return False
    if role not in ("owner", "manager"):
        return False
    return day_status(day) in ("free", "partial")


def day_status_icon(day):
    """Возвращает emoji-иконку для дня: 🟢 свободен, 🟡 частично, 🔴 занят, ⚫ выходной."""
    st = day_status(day)
    return {"free": "🟢", "partial": "🟡", "full": "🔴", "off": "⚫"}.get(st, "⚪")


def day_clickable(day, role):
    """Возвращает True если день можно кликнуть для создания записи (owner/manager)."""
    if day_status(day) == "off":
        return False
    if role not in ("owner", "manager"):
        return False
    return day_status(day) in ("free", "partial")
