"""Бот сервисного центра СЕРВИС для MAX messenger."""

from __future__ import annotations

import asyncio
import logging
import os
import time

import config
from infra.logging_config import setup_logging

setup_logging(log_file="bot.log")
logger = logging.getLogger(__name__)


# ============================================================================
# CORE SYNC BOOTSTRAP
#
# Важно:
# - устанавливаем синхронизацию legacy bookings -> core_orders ДО импорта
#   handler'ов и сервисов, которые могут напрямую импортировать функции
#   из db.bookings;
# - если core-модули отсутствуют или ошибка импорта, бот продолжает работать
#   в старом режиме;
# - отключается переменной окружения:
#       CORE_SYNC_ENABLED=0
# ============================================================================


def _core_sync_enabled() -> bool:
    """
    Проверяет, включена ли автоматическая core-синхронизация.

    По умолчанию включена.
    Отключается переменной окружения:
        CORE_SYNC_ENABLED=0
    """
    raw = os.getenv("CORE_SYNC_ENABLED", "1").strip().lower()
    return raw not in {"0", "false", "no", "off", "disable", "disabled"}


def _install_core_sync() -> None:
    """
    Безопасно устанавливает legacy sync bootstrap для db.bookings.

    Важно:
    - не роняет бота, если core-модули отсутствуют;
    - вызывает install() до импорта handler'ов;
    - патчит функции в db.bookings, чтобы старые вызовы автоматически
      синхронизировались в core_orders.
    """
    if not _core_sync_enabled():
        logger.info("[core-sync] Автоматическая core-синхронизация отключена через CORE_SYNC_ENABLED=0")
        return

    try:
        # Импортируем модуль заранее, чтобы install() мог его патгнуть.
        import db.bookings  # noqa: F401

        from core.infrastructure.adapters.legacy_sync_bootstrap import (
            install as install_core_sync,
        )

        installed = install_core_sync("db.bookings")

        if installed:
            logger.info("[core-sync] Legacy sync bootstrap успешно установлен для db.bookings")
        else:
            logger.info(
                "[core-sync] Legacy sync bootstrap не установил новые обёртки: "
                "возможно, db.bookings недоступен, функции уже обёрнуты или ничего не требовалось"
            )

    except Exception as e:
        # Синхронизация не должна ломать запуск бота.
        logger.warning(f"[core-sync] Не удалось установить legacy sync bootstrap: {e}")


_install_core_sync()


# ============================================================================
# Safe actor context helpers.
#
# Если core-модули не установлены, используем no-op заглушки.
# ============================================================================

try:
    from core.infrastructure.adapters.legacy_sync_bootstrap import (
        set_actor_context as _set_core_actor_context,
        clear_actor_context as _clear_core_actor_context,
    )
except Exception:
    def _set_core_actor_context(**kwargs):
        return None

    def _clear_core_actor_context():
        return None


# ============================================================================
# Обычные импорты проекта.
#
# Они идут ПОСЛЕ установки core sync, чтобы handler'ы и сервисы получили
# уже обёрнутые функции из db.bookings, если импортируют их напрямую.
# ============================================================================

from api import max_api as api
from db import connection as db_conn
from db import clients as clients_repo
from db import managers as managers_repo
from db import masters as masters_repo
from db import repo as db_repo
from handlers import uid, chat, save_chat, is_step_valid, send
from handlers.client.booking import (
    input_phone,
    input_name,
    input_vehicle_info,
    input_comment,
)
from handlers.client.cabinet import save_edit_name, save_resched_comment
from handlers.client.feedback import save_feedback_comment
from handlers.common_search import global_search
from handlers.manager.offline import (
    input_name as off_input_name,
    input_phone as off_input_phone,
    input_vehicle_info as off_input_vehicle_info,
    input_comment as off_input_comment,
)
from handlers.manager.search import do_search
from handlers.manager.booking_manage import (
    save_manager_comment,
    input_mileage,
    input_work_done,
    input_work_parts,
    input_price_service,
    input_price_parts,
    # НОВОЕ — сохранение редактирования текстов:
    save_edit_works_text,
    save_edit_parts_text,
)
from handlers.owner.catalog import save_edit_price, save_edit_stock
from handlers.owner.staff import save_add_manager, save_add_master
from infra import heartbeat, importer
from middlewares import check_rate_limit, RateLimitError
from router import route_callback
from services import reminder_service as reminders
from utils.state import store


_show_main_lock: dict[int, float] = {}
_SHOW_MAIN_COOLDOWN = 5.0


async def handle_update(upd: dict):
    """
    Центральный обработчик апдейта MAX.

    Дополнительно устанавливает actor context для core-sync,
    чтобы события в core_orders знали, от какого user_id пришло действие.
    """
    try:
        user_id = uid(upd)
    except Exception:
        user_id = None

    if user_id:
        _set_core_actor_context(
            actor_type="bot_user",
            actor_id=user_id,
            channel="bot",
        )

    try:
        t = upd.get("update_type")
        if t == "message_created":
            await on_message(upd)
        elif t == "message_callback":
            await on_callback(upd)
        elif t in ("bot_started", "bot_added"):
            save_chat(upd)
            await show_main(upd)
    finally:
        _clear_core_actor_context()


async def show_main(upd):
    user_id = uid(upd)
    chat_id = chat(upd)

    if not user_id or not chat_id:
        return

    now = time.time()
    last = _show_main_lock.get(user_id, 0)
    if now - last < _SHOW_MAIN_COOLDOWN:
        logger.info(f"[show_main] ПРОПУСК ДУБЛЯ user_id={user_id}")
        return
    _show_main_lock[user_id] = now

    store.clear(user_id)
    logger.info(f"[show_main] user_id={user_id}, chat_id={chat_id}")

    if managers_repo.is_owner(user_id):
        from keyboards.manager_kb import owner_menu
        from handlers.manager.dashboard import format_dashboard_summary

        summary = await format_dashboard_summary()
        await send(chat_id, summary, owner_menu())
        return

    if managers_repo.is_manager(user_id):
        from keyboards.manager_kb import manager_menu

        await send(
            chat_id,
            "🧰 *Панель менеджера*\n\n"
            "Доступно: офлайн-запись, история клиентов, поиск, календарь.",
            manager_menu(),
        )
        return

    if masters_repo.is_master(user_id):
        from keyboards.master_kb import master_menu

        counts = {
            "today": db_repo.count_master_today(user_id),
            "active": len(db_repo.master_active_bookings(user_id)),
        }
        await send(
            chat_id,
            f"🔧 *Панель мастера*\n\n"
            f"Записей на сегодня: {counts['today']}\n"
            f"Всего активных: {counts['active']}",
            master_menu(counts),
        )
        return

    from keyboards.client_kb import main_menu

    await send(
        chat_id,
        "Здравствуйте! Это бот сервисного центра.\n"
        "Записывайтесь на обслуживание, смотрите свои записи "
        "и оставляйте отзывы.",
        main_menu(),
    )


async def on_message(upd):
    save_chat(upd)
    user_id = uid(upd)
    chat_id = chat(upd)
    text = (
        upd.get("message", {}).get("body", {}).get("text")
        or upd.get("text")
        or ""
    ).strip()
    step = store.step(user_id)

    try:
        check_rate_limit(user_id)
    except RateLimitError:
        return

    logger.info(f"[on_message] uid={user_id} text='{text[:50]}' step={step}")

    for prefix in ("/найти ", "/find "):
        if text.lower().startswith(prefix):
            if managers_repo.is_manager(user_id) or managers_repo.is_owner(user_id):
                query = text[len(prefix):]
                return await global_search(upd, query)

    if text.startswith("/goto"):
        if managers_repo.is_manager(user_id) or managers_repo.is_owner(user_id):
            parts = text.split()
            if len(parts) == 2 and parts[1].isdigit():
                from handlers.manager.booking_manage import view_booking

                return await view_booking(upd, int(parts[1]))

    if text.startswith(("/start", "/help", "/cancel")):
        return await show_main(upd)

    # --- Шаги FSM ---
    if step == "phone":
        return await input_phone(upd, text)
    if step == "name":
        return await input_name(upd, text)
    if step == "vehicle_info":
        return await input_vehicle_info(upd, text)
    if step == "comment":
        return await input_comment(upd, text)
    if step == "edit_name":
        return await save_edit_name(upd, text)
    if step == "resched_comment":
        return await save_resched_comment(upd, text)
    if step == "fb_comment":
        return await save_feedback_comment(upd, text)
    if step == "work_mileage":
        return await input_mileage(upd, text)
    if step == "work_done":
        return await input_work_done(upd, text)
    if step == "work_parts":
        return await input_work_parts(upd, text)
    if step == "manager_comment":
        return await save_manager_comment(upd, text)
    if step == "price_service":
        return await input_price_service(upd, text)
    if step == "price_parts":
        return await input_price_parts(upd, text)
    if step == "cat_edit_price":
        return await save_edit_price(upd, text)
    if step == "cat_edit_stock":
        return await save_edit_stock(upd, text)
    if step == "mgr_add":
        return await save_add_manager(upd, text)
    if step == "master_add":
        return await save_add_master(upd, text)
    if step == "mg_search":
        return await do_search(upd, text)
    if step == "unified_search":
        return await global_search(upd, text)
    if step == "off_name":
        return await off_input_name(upd, text)
    if step == "off_phone":
        return await off_input_phone(upd, text)
    if step == "off_vehicle_info":
        return await off_input_vehicle_info(upd, text)
    if step == "off_comment":
        return await off_input_comment(upd, text)

    # --- НОВОЕ: редактирование текстов ---
    if step == "edit_works_text":
        return await save_edit_works_text(upd, text)
    if step == "edit_parts_text":
        return await save_edit_parts_text(upd, text)

    await show_main(upd)


async def on_callback(upd):
    save_chat(upd)
    payload = upd.get("payload") or upd.get("callback", {}).get("payload") or ""
    cb_id = upd.get("callback_id") or upd.get("callback", {}).get("callback_id")
    chat_id = chat(upd)
    user_id = uid(upd)
    step = store.step(user_id)

    logger.info(
        f"[on_callback] payload='{payload}' chat={chat_id} uid={user_id} step={step}"
    )

    if not is_step_valid(payload, step):
        logger.warning(f"УСТАРЕВШАЯ КНОПКА: payload='{payload}' step={step}")
        if cb_id:
            try:
                await api.answer_callback(cb_id, chat_id=chat_id)
            except Exception:
                pass
        return

    if payload in ("ignore", "cal:ignore"):
        if cb_id:
            try:
                await api.answer_callback(cb_id, chat_id=chat_id)
            except Exception:
                pass
        return

    try:
        await route_callback(upd, payload)
    except Exception as e:
        logger.exception(f"Callback error '{payload}': {e}")
    finally:
        if cb_id:
            try:
                await api.answer_callback(cb_id, chat_id=chat_id)
            except Exception as e:
                logger.debug(f"answer_callback error: {e}")


async def polling_loop():
    marker = None
    logger.info("Бот MAX запущен (Long Polling)")

    while True:
        try:
            updates, marker = await api.get_updates(marker, timeout=25)
            heartbeat.write_polling_heartbeat()

            for upd in updates:
                try:
                    await handle_update(upd)
                except Exception as e:
                    logger.exception(f"handle_update error: {e}")

        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error(f"polling error: {e}")
            await asyncio.sleep(3)


async def background_jobs():
    await asyncio.sleep(60)

    while True:
        try:
            reminders.maintenance_sweep()

            from middlewares.rate_limit import cleanup

            cleanup()
        except Exception as e:
            logger.error(f"background_jobs error: {e}")

        await asyncio.sleep(6 * 3600)


async def main():
    base_dir = os.path.dirname(os.path.abspath(__file__))

    heartbeat.init(base_dir)
    heartbeat.start(interval=5)
    logger.info("Heartbeat запущен ДО импорта (в отдельном потоке)")

    db_conn.init_db()
    logger.info("База данных инициализирована")

    importer.start_background(
        parts_path=config.PARTS_CSV_PATH,
        works_path=config.WORKS_CSV_PATH,
    )
    logger.info("Фоновый импорт CSV запущен")

    me = await api.get_me()
    if me:
        logger.info(
            f"Подключено к MAX как {me.get('name') or me.get('first_name')} "
            f"(id={me.get('user_id')})"
        )
    else:
        logger.error("Не удалось получить /me")
        await api.close_session()
        return

    await api.set_commands(
        [
            {"name": "start", "description": "Главное меню"},
            {"name": "help", "description": "Справка"},
            {"name": "cancel", "description": "Отменить текущее действие"},
            {"name": "goto", "description": "Перейти к записи по номеру"},
            {"name": "найти", "description": "Единый поиск (для персонала)"},
        ]
    )

    loop = asyncio.get_running_loop()

    async def _notify(chat_id, text, rows=None):
        return await api.send_message(chat_id, text, rows)

    reminders.init(loop, _notify)
    reminders.restore()

    asyncio.create_task(background_jobs())

    try:
        await polling_loop()
    finally:
        reminders.stop()
        heartbeat.stop()
        await api.close_session()
        db_conn.close_db()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Остановлено вручную")