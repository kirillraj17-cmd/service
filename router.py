"""Центральный роутер callback'ов."""
import logging

from handlers import uid, chat, send
from handlers.client.booking import (
    start_booking, input_phone, input_name, on_pick,
    input_vehicle_info, input_comment, do_confirm,
)
from handlers.client.cabinet import (
    open_cabinet, on_cabinet, on_client_booking, on_client_booking2,
    save_resched_comment,
)
from handlers.client.feedback import start_feedback, on_feedback
from handlers.client.contacts import show_contacts, show_map
from handlers.common_search import start_unified_search
from handlers.master.panel import on_master_self
from handlers.manager.dashboard import (
    show_dashboard, show_pending, show_in_progress, show_overdue,
    show_today, show_dates, show_date_bookings, show_history,
)
from handlers.manager.calendar import open_calendar, on_calendar_day
from handlers.manager.offline import (
    start_offline, on_vehicle, on_service, on_date, on_time, confirm,
)
from handlers.manager.blocks import (
    open_block, start_new_block, on_date as blk_on_date,
    on_time as blk_on_time, on_duration, show_list, delete_block,
)
from handlers.manager.attention import (
    show_attention, show_attention_bookings,
)
from handlers.manager.booking_manage import (
    view_booking, view_client, delete_client, delete_client_bookings,
    confirm_delete, confirm_booking, start_work, complete, cancel,
    send_message_to_client, start_manager_comment, pick_master,
    set_master, start_work_text, skip_prices,
    remind_client, copy_client_data, stats_client,
    start_prices_edit,
    # НОВОЕ — редактирование текстов:
    start_edit_works_text, start_edit_parts_text,
)
from handlers.owner.catalog import (
    show_catalog, show_status, show_import_info,
    show_parts, show_parts_in_cc, show_parts_categories, show_parts_list,
    show_part, start_edit_price, start_edit_stock, delete_part,
    show_low_stock, show_top_parts, show_rev_parts,
    show_works, show_works_in_cc, show_works_list, show_work, show_top_works,
)
from handlers.owner.analytics import (
    show_stats_menu, show_revenue, show_revenue_months,
    show_revenue_services, show_top_clients, show_visits,
    show_top_parts as analytics_top_parts, show_months, show_weekdays,
    show_period_menu, show_period_stats, show_masters_stats,
)
from handlers.owner.export import show_export_menu, export_days, export_all_clients
from handlers.owner.staff import (
    show_managers, start_add_manager, delete_manager,
    show_masters, start_add_master, show_master_info,
    deactivate_master, activate_master, delete_master as delete_master_staff,
)
from middlewares import (
    require_owner, require_manager, require_master,
    AccessDeniedError, check_rate_limit, RateLimitError,
)

logger = logging.getLogger(__name__)


async def route_callback(upd, payload: str):
    """Центральный роутер."""
    user_id = uid(upd)
    chat_id = chat(upd)

    try:
        check_rate_limit(user_id)
    except RateLimitError:
        return

    parts = payload.split(":")
    kind = parts[0] if parts else ""

    try:
        # ---------- НАВИГАЦИЯ ----------
        if payload == "nav:main":
            from keyboards.client_kb import main_menu
            return await send(chat_id,
                              "Здравствуйте! Это бот сервисного центра.\n"
                              "Записывайтесь на обслуживание, смотрите свои записи "
                              "и оставляйте отзывы.",
                              main_menu())

        if payload == "nav:owner_menu":
            from db import managers as managers_repo
            from keyboards.manager_kb import owner_menu
            from handlers.manager.dashboard import format_dashboard_summary
            if managers_repo.is_owner(user_id):
                summary = await format_dashboard_summary()
                return await send(chat_id, summary, owner_menu())
            return

        if payload == "nav:book":     return await start_booking(upd)
        if payload == "nav:cabinet":  return await open_cabinet(upd)
        if payload == "nav:feedback": return await start_feedback(upd)
        if payload == "nav:confirm":  return await do_confirm(upd)
        if payload == "nav:contacts": return await show_contacts(upd)
        if payload == "nav:map":      return await show_map(upd)

        if kind == "pick":  return await on_pick(upd, parts)
        if kind == "cab":   return await on_cabinet(upd, parts)
        if kind == "cb":    return await on_client_booking(upd, parts)
        if kind == "cb2":   return await on_client_booking2(upd, parts)
        if kind == "fb":    return await on_feedback(upd, parts)

        # ---------- OWNER-ONLY подменю ----------
        if kind == "own":
            try:
                require_owner(user_id)
            except AccessDeniedError:
                return await send(chat_id, "Только для владельца.")
            action = parts[1] if len(parts) > 1 else ""
            from keyboards.manager_kb import (
                owner_bookings_kb, owner_clients_kb,
                owner_analytics_kb, owner_admin_kb,
            )
            if action == "bookings":
                return await send(chat_id, "📅 *Работа с записями*\n\nВыберите:",
                                  owner_bookings_kb())
            if action == "clients":
                return await send(chat_id, "👥 *Работа с клиентами*\n\nВыберите:",
                                  owner_clients_kb())
            if action == "analytics":
                return await send(chat_id, "📊 *Аналитика*\n\nВыберите:",
                                  owner_analytics_kb())
            if action == "admin":
                return await send(chat_id, "⚙️ *Управление*\n\nВыберите:",
                                  owner_admin_kb())
            return

        # ---------- МАСТЕР ----------
        if kind == "m":
            try:
                require_master(user_id)
            except AccessDeniedError:
                return await send(chat_id, "У вас нет прав мастера.")
            return await on_master_self(upd, parts)

        # ---------- OWNER-ONLY (каталог, аналитика, экспорт, блокировки) ----------
        if kind == "cat":
            try:
                require_owner(user_id)
            except AccessDeniedError:
                return await send(chat_id, "Каталог доступен только владельцу.")
            return await _route_catalog(upd, parts)

        if kind == "st":
            try:
                require_owner(user_id)
            except AccessDeniedError:
                return await send(chat_id, "Аналитика только для владельца.")
            return await _route_stats(upd, parts)

        if kind == "exp":
            try:
                require_owner(user_id)
            except AccessDeniedError:
                return await send(chat_id, "Экспорт только для владельца.")
            return await _route_export(upd, parts)

        if kind == "blk":
            try:
                require_owner(user_id)
            except AccessDeniedError:
                return await send(chat_id, "Только для владельца.")
            return await _route_blocks(upd, parts)

        # ---------- МЕНЕДЖЕР + ВЛАДЕЛЕЦ ----------
        if kind == "mg":
            owner_only = {
                "managers", "mgr_add", "mgr_del",
                "masters_list", "master_add", "master_info",
                "master_deactivate", "master_activate", "master_del",
                "stats_menu", "block",
                "attention", "attOverdue", "attNoMaster", "attNoPrice",
                "unified_search",
            }
            if len(parts) >= 2 and parts[1] in owner_only:
                try:
                    require_owner(user_id)
                except AccessDeniedError:
                    return await send(chat_id, "Только для владельца.")
            else:
                try:
                    require_manager(user_id)
                except AccessDeniedError:
                    return await send(chat_id, "У вас нет прав менеджера.")
            return await _route_manager(upd, parts)

        # ---------- КАРТОЧКА ЗАПИСИ ----------
        if kind == "bk":
            from db import masters as masters_repo
            from db import bookings as bookings_repo
            from db import managers as managers_repo

            is_manager = (managers_repo.is_manager(user_id)
                          or managers_repo.is_owner(user_id))
            is_master_owner = False
            if masters_repo.is_master(user_id) and len(parts) >= 3:
                try:
                    bid_check = int(parts[2])
                    is_master_owner = bookings_repo.can_master_access_booking(
                        user_id, bid_check)
                except (ValueError, IndexError):
                    pass

            if not (is_manager or is_master_owner):
                return await send(chat_id, "Нет доступа к этой записи.")
            return await _route_booking_manage(upd, parts)

        # ---------- ОФЛАЙН / КАЛЕНДАРЬ ----------
        if kind == "off":
            try:
                require_manager(user_id)
            except AccessDeniedError:
                return await send(chat_id, "У вас нет прав менеджера.")
            return await _route_offline(upd, parts)

        if kind == "cal":
            try:
                require_manager(user_id)
            except AccessDeniedError:
                return await send(chat_id, "У вас нет прав менеджера.")
            return await _route_calendar(upd, parts)

        logger.warning(f"Неизвестный payload: {payload}")

    except AccessDeniedError as e:
        logger.warning(f"Access denied: user={user_id} payload={payload} reason={e}")
        await send(chat_id, f"⛔ {e}")
    except Exception as e:
        logger.exception(f"Route error payload={payload}: {e}")
        await send(chat_id, "⚠️ Произошла ошибка. Попробуйте ещё раз.")


# ---------- ПОДРОУТЕРЫ ----------

async def _route_manager(upd, parts):
    action = parts[1]

    if action == "refresh":
        from keyboards.manager_kb import manager_menu, owner_menu
        from db import managers as managers_repo
        from handlers.manager.dashboard import format_dashboard_summary
        user_id = uid(upd)
        if managers_repo.is_owner(user_id):
            summary = await format_dashboard_summary()
            return await send(chat(upd), summary, owner_menu())
        return await send(chat(upd), "🧰 Панель менеджера", manager_menu())

    if action == "dashboard":   return await show_dashboard(upd)
    if action == "pending":     return await show_pending(upd)
    if action == "in_progress": return await show_in_progress(upd)
    if action == "overdue":     return await show_overdue(upd)
    if action == "today":       return await show_today(upd)
    if action == "dates":       return await show_dates(upd)
    if action == "date":        return await show_date_bookings(upd, parts[2])
    if action == "history":     return await show_history(upd)
    if action == "client":      return await view_client(upd, parts[2])
    if action == "clientDel":   return await delete_client(upd, parts[2])
    if action == "clientDelBookings": return await delete_client_bookings(upd, parts[2])
    if action == "confirmDel":  return await confirm_delete(upd, parts[2], parts[3])
    if action == "search":
        from handlers.manager.search import start_search
        return await start_search(upd)
    if action == "unified_search":
        return await start_unified_search(upd)

    if action == "attention":    return await show_attention(upd)
    if action == "attOverdue":   return await show_attention_bookings(upd, "overdue")
    if action == "attNoMaster":  return await show_attention_bookings(upd, "no_master")
    if action == "attNoPrice":   return await show_attention_bookings(upd, "no_price")

    if action == "stats_menu":  return await show_stats_menu(upd)
    if action == "managers":    return await show_managers(upd)
    if action == "mgr_add":     return await start_add_manager(upd)
    if action == "mgr_del":     return await delete_manager(upd, int(parts[2]))
    if action == "offline":     return await start_offline(upd)
    if action == "calendar":    return await open_calendar(upd)
    if action == "block":       return await open_block(upd)
    if action == "masters_list": return await show_masters(upd)
    if action == "master_add":  return await start_add_master(upd)
    if action == "master_info": return await show_master_info(upd, int(parts[2]))
    if action == "master_deactivate": return await deactivate_master(upd, int(parts[2]))
    if action == "master_activate": return await activate_master(upd, int(parts[2]))
    if action == "master_del": return await delete_master_staff(upd, int(parts[2]))


async def _route_booking_manage(upd, parts):
    action = parts[1]
    bid = int(parts[2])
    if action == "view":      return await view_booking(upd, bid)
    if action == "confirm":   return await confirm_booking(upd, bid)
    if action == "start":     return await start_work(upd, bid)
    if action == "complete":  return await complete(upd, bid)
    if action == "cancel":    return await cancel(upd, bid)
    if action == "msg":       return await send_message_to_client(upd, bid)
    if action == "mcomment":  return await start_manager_comment(upd, bid)
    if action == "master":    return await pick_master(upd, bid)
    if action == "setmaster": return await set_master(upd, bid, int(parts[3]))
    if action == "work":      return await start_work_text(upd, bid)
    if action == "prices":    return await start_prices_edit(upd, bid)
    if action == "skipPrices": return await skip_prices(upd, bid)
    if action == "remind":     return await remind_client(upd, bid)
    if action == "copy":       return await copy_client_data(upd, bid)
    if action == "statsClient": return await stats_client(upd, bid)
    # НОВОЕ — редактирование текстов
    if action == "editworks": return await start_edit_works_text(upd, bid)
    if action == "editparts": return await start_edit_parts_text(upd, bid)


async def _route_stats(upd, parts):
    action = parts[1]
    if action == "revenue":          return await show_revenue(upd)
    if action == "period":           return await show_period_menu(upd)
    if action == "period1":          return await show_period_stats(upd, 1)
    if action == "period7":          return await show_period_stats(upd, 7)
    if action == "period30":         return await show_period_stats(upd, 30)
    if action == "period90":         return await show_period_stats(upd, 90)
    if action == "revenue_months":   return await show_revenue_months(upd)
    if action == "revenue_services": return await show_revenue_services(upd)
    if action == "masters":          return await show_masters_stats(upd)
    if action == "top_clients":      return await show_top_clients(upd)
    if action == "visits":           return await show_visits(upd)
    if action == "top_parts":        return await analytics_top_parts(upd)
    if action == "months":           return await show_months(upd)
    if action == "weekdays":         return await show_weekdays(upd)
    if action == "export":           return await show_export_menu(upd)


async def _route_export(upd, parts):
    action = parts[1]
    if action == "day":     return await export_days(upd, 1)
    if action == "week":    return await export_days(upd, 7)
    if action == "month":   return await export_days(upd, 30)
    if action == "clients": return await export_all_clients(upd)


async def _route_catalog(upd, parts):
    action = parts[1]

    if action == "menu":      return await show_catalog(upd)
    if action == "status":    return await show_status(upd)
    if action == "import":    return await show_import_info(upd)
    if action == "parts":     return await show_parts(upd)

    if action == "partcc":
        if len(parts) >= 4 and parts[-1].lstrip("-").isdigit():
            page = int(parts[-1])
            cc_category = ":".join(parts[2:-1])
        else:
            page = 0
            cc_category = ":".join(parts[2:])
        return await show_parts_in_cc(upd, cc_category, page)

    if action == "partmodel":
        return await show_parts_categories(upd, ":".join(parts[2:]))

    if action == "partcat":
        if len(parts) >= 5 and parts[-1].lstrip("-").isdigit():
            page = int(parts[-1])
            category = parts[-2]
            model = ":".join(parts[2:-2])
        elif len(parts) == 4:
            model, category, page = parts[2], parts[3], 0
        else:
            model = parts[2]
            category = ":".join(parts[3:])
            page = 0
        return await show_parts_list(upd, model, category, page)

    if action == "part":      return await show_part(upd, ":".join(parts[2:]))
    if action == "editPrice": return await start_edit_price(upd, ":".join(parts[2:]))
    if action == "editStock": return await start_edit_stock(upd, ":".join(parts[2:]))
    if action == "delPart":   return await delete_part(upd, ":".join(parts[2:]))
    if action == "low_stock": return await show_low_stock(upd)
    if action == "top_parts": return await show_top_parts(upd)
    if action == "rev_parts": return await show_rev_parts(upd)
    if action == "works":     return await show_works(upd)

    if action == "workcc":
        if len(parts) >= 4 and parts[-1].lstrip("-").isdigit():
            page = int(parts[-1])
            cc_category = ":".join(parts[2:-1])
        else:
            page = 0
            cc_category = ":".join(parts[2:])
        return await show_works_in_cc(upd, cc_category, page)

    if action == "workmodel":
        if len(parts) >= 4 and parts[-1].lstrip("-").isdigit():
            page = int(parts[-1])
            model = ":".join(parts[2:-1])
        else:
            model, page = ":".join(parts[2:]), 0
        return await show_works_list(upd, model, page)

    if action == "work":      return await show_work(upd, ":".join(parts[2:]))
    if action == "top_works": return await show_top_works(upd)


async def _route_offline(upd, parts):
    action = parts[1]
    if action == "vehicle": return await on_vehicle(upd, ":".join(parts[2:]))
    if action == "service": return await on_service(upd, ":".join(parts[2:]))
    if action == "date":    return await on_date(upd, ":".join(parts[2:]))
    if action == "time":    return await on_time(upd, ":".join(parts[2:]))
    if action == "confirm": return await confirm(upd)


async def _route_calendar(upd, parts):
    action = parts[1]
    if action == "ignore": return
    if action == "day":    return await on_calendar_day(upd, ":".join(parts[2:]))


async def _route_blocks(upd, parts):
    action = parts[1]
    if action == "new":  return await start_new_block(upd)
    if action == "date": return await blk_on_date(upd, ":".join(parts[2:]))
    if action == "time": return await blk_on_time(upd, ":".join(parts[2:]))
    if action == "dur":  return await on_duration(upd, parts[2])
    if action == "list": return await show_list(upd)
    if action == "del":  return await delete_block(upd, int(parts[2]))