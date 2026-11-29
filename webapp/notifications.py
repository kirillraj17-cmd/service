"""Уведомления из веб-интерфейса.

Веб-сервер и бот — разные процессы, но оба используют один BOT_TOKEN
и один SQLite (chat_id пользователей). Поэтому веб может отправлять
уведомления через services.notification_service напрямую.
Также пишет in-web уведомления (web_notifications) для звуковых алертов в браузере.
"""
import logging
import asyncio

from services.notification_service import (
    notify as _notify,
    notify_all_staff as _notify_all_staff,
    btn_open_booking,
)
from api import max_api as api

logger = logging.getLogger(__name__)


def _web_emit(ntype, title, body, booking_id=None, to_owner=False, to_master_id=None, to_staff=False, to_elena=False):
    try:
        from webapp import web_notifications as wn
        if to_owner:
            wn.emit_for_owner(ntype, title, body, booking_id=booking_id)
        if to_staff:
            wn.emit_for_staff(ntype, title, body, booking_id=booking_id)
        if to_elena:
            wn.emit_for_role("elena", ntype, title, body, booking_id=booking_id)
        if to_master_id:
            wn.emit_for_master(to_master_id, ntype, title, body, booking_id=booking_id)
    except Exception as e:
        logger.error(f"[webapp.notify] web emit failed: {e}")


async def notify_user(user_id: int, text: str, rows=None) -> None:
    """Уведомить одного пользователя (по user_id из MAX)."""
    try:
        await _notify(user_id, text, rows)
    except Exception as e:
        logger.error(f"[webapp.notify] ошибка notify {user_id}: {e}")


async def notify_staff(text: str, rows=None, exclude_user_id: int | None = None) -> None:
    """Уведомить всех менеджеров + владельца."""
    try:
        await _notify_all_staff(text, rows, exclude_user_id=exclude_user_id)
    except Exception as e:
        logger.error(f"[webapp.notify] ошибка notify_all_staff: {e}")


async def notify_booking_action(action: str, user: dict, b: dict,
                                extra: str = "") -> None:
    """Универсальное уведомление о действии с записью.

    action: 'confirm' | 'start' | 'complete' | 'cancel' | 'update'
    user:   текущий веб-юзер (кто сделал)
    b:      запись (dict)
    """
    bid = b.get("id")
    name = b.get("full_name", "—")
    phone = b.get("phone", "—")
    d = b.get("booking_date", "—")
    t = b.get("booking_time", "—")
    svc = b.get("service_type", "—")
    master = b.get("master_name") or "—"
    who = f"🌐 {user.get('username', 'web')}" if user else "🌐 web"
    rows = btn_open_booking(bid) if bid else None

    client_text = None
    if action == "confirm":
        staff_text = (
            f"✅ *Запись подтверждена* (через веб)\n"
            f"👤 {name}\n📞 {phone}\n"
            f"🔧 {svc}\n📅 {d} в {t}\n"
            f"✏️ Кем: {who}"
        )
        client_text = f"✅ Ваша запись #{bid} на {d} в {t} подтверждена. Ждём вас!"
        _web_emit("booking_confirm", f"Запись #{bid} подтверждена", f"{name} · {d} {t} · {svc}", bid, to_owner=True, to_staff=True)
    elif action == "start":
        staff_text = (
            f"🛠 *Начата работа* (через веб)\n"
            f"👤 {name}\n🔧 {svc}\n"
            f"🧑‍🔧 Мастер: {master}\n"
            f"✏️ Кем: {who}"
        )
        client_text = f"🛠 Работы по записи #{bid} начались. Сообщим, когда будет готово."
        _web_emit("booking_start", f"Мастер приступил к работе #{bid}", f"{name} · {svc} · {master}", bid, to_owner=True, to_staff=True)
    elif action == "complete":
        total = (b.get("price_service") or 0) + (b.get("price_parts") or 0)
        staff_text = (
            f"🏁 *Запись завершена* (через веб)\n"
            f"👤 {name}\n🔧 {svc}\n"
            f"🧑‍🔧 Мастер: {master}\n"
            f"💰 Итого: {total}\n"
            f"✏️ Кем: {who}"
        )
        client_text = f"🏁 Работы по записи #{bid} завершены. Будем рады отзыву — напишите боту /start."
        _web_emit("booking_complete", f"Мастер закончил работу #{bid}", f"{name} · итого {total} ₽", bid, to_owner=True, to_staff=True)
        # Елене — уведомление только когда запись завершает владелец (после добавления работ/цен)
        actor_role = (user or {}).get("role")
        if actor_role == "owner":
            _web_emit(
                "work_order_ready",
                f"Готово к заказ-наряду: запись #{bid}",
                f"{name} · {svc} · итого {total} ₽ · работы и запчасти заполнены",
                bid,
                to_elena=True,
            )
    elif action == "cancel":
        staff_text = (
            f"❌ *Запись отменена* (через веб)\n"
            f"👤 {name}\n📞 {phone}\n"
            f"📅 {d} в {t}\n"
            f"✏️ Кем: {who}"
        )
        client_text = f"❌ Ваша запись #{bid} на {d} отменена."
        _web_emit("booking_cancel", f"Запись #{bid} отменена", f"{name} · {d} {t}", bid, to_owner=True, to_staff=True)
    else:  # update
        changes = extra or "изменения"
        staff_text = (
            f"✏️ *Запись изменена* (через веб)\n"
            f"👤 {name}\n🔧 {svc}\n"
            f"📅 {d} в {t}\n"
            f"📝 {changes}\n"
            f"✏️ Кем: {who}"
        )
        extra_l = (extra or "").lower()
        if "работ" in extra_l or "запчаст" in extra_l or "пробег" in extra_l:
            _web_emit("booking_work_parts", f"Мастер добавил работы/запчасти #{bid}", f"{name} · {changes}", bid, to_owner=True)
        else:
            _web_emit("booking_update", f"Запись #{bid} изменена", f"{name} · {changes}", bid, to_owner=True, to_staff=True)
        # если запись уже завершена и владелец обновил цены/состав — Елене актуализация для заказ-наряда
        if str(b.get("status")) == "completed":
            actor_role = (user or {}).get("role")
            if actor_role == "owner":
                total = (b.get("price_service") or 0) + (b.get("price_parts") or 0)
                _web_emit("work_order_ready", f"Обновлено для заказ-наряда: запись #{bid}", f"{name} · итого {total} ₽", bid, to_elena=True)

    await notify_staff(staff_text, rows=rows)
    if client_text and b.get("user_id"):
        await notify_user(b["user_id"], client_text,
                          [[api.button("🏠 В меню", "nav:main")]])


def schedule(coro):
    """Планирует отправку в фоне, не блокируя HTTP-ответ."""
    try:
        loop = asyncio.get_event_loop()
        loop.create_task(coro)
    except Exception as e:
        logger.error(f"[webapp.notify] не удалось запланировать: {e}")
