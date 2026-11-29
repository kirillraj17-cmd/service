"""Напоминания клиентам: за 24 ч и за 1 ч до визита, плюс периодическая
проверка «пора на ТО» (maintenance sweep).

Использует asyncio-native планирование вместо threading.Timer.
"""
import asyncio
import logging
from datetime import date, datetime, time

import config
from db import bookings as bookings_repo
from db import clients as clients_repo

logger = logging.getLogger(__name__)

_loop: asyncio.AbstractEventLoop | None = None
_notify_coro = None  # async def notify(chat_id, text, rows=None)
_timers: dict[int, list[asyncio.TimerHandle]] = {}


def init(loop: asyncio.AbstractEventLoop, notify_coro) -> None:
    """Инициализация сервиса. Вызывается один раз из bot.main()."""
    global _loop, _notify_coro
    _loop = loop
    _notify_coro = notify_coro
    logger.info("[reminder_service] инициализирован")


def _schedule_at(run_at: datetime, callback, *args) -> asyncio.TimerHandle | None:
    """Планирует однократный вызов callback(*args) в момент run_at через asyncio."""
    if _loop is None:
        logger.error("[reminder_service] loop not initialized")
        return None
    delay = (run_at - datetime.now()).total_seconds()
    if delay <= 0:
        return None
    h = _loop.call_later(delay, callback, *args)
    return h


def _send_reminder(chat_id: int, text: str) -> None:
    """Вызывается из таймера asyncio — планирует корутину в основном loop."""
    if _loop is None or _notify_coro is None:
        logger.error("[reminder_service] сервис не инициализирован")
        return
    try:
        future = asyncio.run_coroutine_threadsafe(_notify_coro(chat_id, text), _loop)
    except Exception as e:
        logger.error(f"[reminder_service] ошибка отправки напоминания: {e}")


def schedule_visit(booking_id: int, chat_id: int, visit_date: date,
                   visit_time: time, service_type: str) -> None:
    """Планирует напоминания за 24ч и за 1ч до визита."""
    if not config.REMINDER_BEFORE_VISIT:
        return
    visit_dt = datetime.combine(visit_date, visit_time)
    timers = []

    run_24h = visit_dt - config.REMINDER_24H
    text_24h = (
        f"🔔 Напоминаем: завтра ({visit_date.strftime('%d.%m.%Y')}) в "
        f"{visit_time.strftime('%H:%M')} у вас запись на «{service_type}».\n"
        f"Ждём вас!"
    )
    t24 = _schedule_at(run_24h, _send_reminder, chat_id, text_24h)
    if t24:
        timers.append(t24)

    run_1h = visit_dt - config.REMINDER_1H
    text_1h = (
        f"⏰ Напоминаем: через час, в {visit_time.strftime('%H:%M')}, "
        f"у вас запись на «{service_type}»."
    )
    t1 = _schedule_at(run_1h, _send_reminder, chat_id, text_1h)
    if t1:
        timers.append(t1)

    if timers:
        _timers[booking_id] = timers
        logger.info(f"[reminder_service] запланированы напоминания для записи #{booking_id}")


def cancel_visit(booking_id: int) -> None:
    """Отменяет запланированные напоминания (при переносе, отмене, завершении)."""
    timers = _timers.pop(booking_id, [])
    for h in timers:
        try:
            h.cancel()
        except Exception:
            pass
    if timers:
        logger.info(f"[reminder_service] напоминания для записи #{booking_id} отменены")


def restore() -> None:
    """Восстанавливает напоминания для всех активных будущих записей после
    перезапуска бота."""
    try:
        rows = bookings_repo.upcoming_active()
    except Exception as e:
        logger.error(f"[reminder_service] restore: ошибка чтения записей: {e}")
        return

    restored = 0
    for b in rows:
        chat_id = clients_repo.get_chat_id(b["user_id"]) if b.get("user_id") else None
        if not chat_id:
            continue
        try:
            h, m = b["booking_time"].split(":")
            d = date.fromisoformat(b["booking_date"])
            t = time(int(h), int(m))
            schedule_visit(b["id"], chat_id, d, t, b["service_type"])
            restored += 1
        except Exception as e:
            logger.error(f"[reminder_service] restore: запись #{b.get('id')}: {e}")
    logger.info(f"[reminder_service] восстановлено напоминаний: {restored}")


def stop() -> None:
    """Останавливает все таймеры (при выключении бота)."""
    all_timers = list(_timers.values())
    _timers.clear()
    count = 0
    for timers in all_timers:
        for h in timers:
            try:
                h.cancel()
                count += 1
            except Exception:
                pass
    logger.info(f"[reminder_service] остановлено таймеров: {count}")


def maintenance_sweep() -> None:
    """Периодическая проверка клиентов, которым пора на ТО.

    Вызывается из bot.background_jobs() раз в несколько часов.
    """
    if _loop is None or _notify_coro is None:
        logger.warning("[reminder_service] maintenance_sweep: сервис не инициализирован")
        return
    try:
        due = clients_repo.clients_due_maintenance(
            config.MAINTENANCE_REMINDER_DAYS,
            config.MAINTENANCE_COOLDOWN_DAYS,
        )
    except Exception as e:
        logger.error(f"[reminder_service] maintenance_sweep: ошибка выборки: {e}")
        return

    sent = 0
    for c in due:
        chat_id = clients_repo.get_chat_id(c["user_id"])
        if not chat_id:
            continue
        text = (
            f"🔧 Похоже, пора на плановое ТО!\n"
            f"Прошло {c['days_since']} дней с последнего визита "
            f"({c['last_date']}).\n\n"
            f"Запишитесь заранее, чтобы выбрать удобное время."
        )
        try:
            _send_reminder(chat_id, text)
            clients_repo.mark_reminder_sent(c["user_id"])
            sent += 1
        except Exception as e:
            logger.error(f"[reminder_service] ошибка напоминания о ТО для {c['user_id']}: {e}")

    if sent:
        logger.info(f"[reminder_service] maintenance_sweep: отправлено {sent} напоминаний")

