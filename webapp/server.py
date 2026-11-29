"""FastAPI-приложение — веб-интерфейс СЕРВИС."""
import logging
import os
import tempfile
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from db import connection as db_conn
from middlewares.rate_limit import check_rate_limit
from webapp import auth, audit, db_users, web_notifications
from webapp.api import analytics as analytics_api
from webapp.api import bookings as bookings_api
from webapp.api import catalog as catalog_api
from webapp.api import clients as clients_api
from webapp.api import dashboard as dashboard_api
from webapp.api import masters as masters_api
from webapp.core_orders import router as core_orders_router

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(title="СЕРВИС Admin", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
app.include_router(core_orders_router)


def _query_string(filters: dict) -> str:
    parts = []
    for k, v in filters.items():
        if v:
            parts.append(f"{k}={quote(str(v))}")
    return ("&".join(parts) + "&") if parts else ""


def _render(request, name, context=None, user=None):
    ctx = {"request": request, "user": user}
    if context:
        ctx.update(context)
    return templates.TemplateResponse(request=request, name=name, context=ctx)


def _client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else ""


def _check_csrf(request: Request) -> bool:
    referer = request.headers.get("referer") or ""
    host = request.headers.get("host") or ""
    return host in referer or not host


async def _require_csrf(request: Request) -> bool:
    return _check_csrf(request)


# ---------- Startup ----------
@app.on_event("startup")
async def on_startup():
    try:
        db_conn.init_db()
        audit.init_audit_table()
        web_notifications.init_web_notifications_table()
        logger.info("[webapp] БД инициализирована")
        if not db_users.has_any_owner():
            pwd = os.getenv("WEB_PASSWORD", "admin")
            pwd_hash = auth.hash_password(pwd)
            db_users.create("owner", pwd_hash, "owner")
            logger.info("[webapp] Владелец 'owner' создан.")
    except Exception as e:
        logger.exception(f"[webapp] ошибка init_db: {e}")


# ---------- Root / Login / Logout ----------
def _home_url(user: dict | None) -> str:
    if not user:
        return "/login"
    role = user.get("role")
    if role == "manager":
        return "/calendar"
    if role in ("elena", "master"):
        return "/bookings"
    return "/dashboard"


@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    user = auth.get_current_user(request)
    if user:
        return RedirectResponse(url=_home_url(user), status_code=302)
    return RedirectResponse(url="/login", status_code=302)


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, error: str = ""):
    user = auth.get_current_user(request)
    if user:
        return RedirectResponse(url=_home_url(user), status_code=302)
    return _render(request, "login.html", {"error": error})


@app.post("/login")
async def login_submit(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
):
    check_rate_limit(_client_ip(request))
    user = auth.authenticate(username, password)
    if not user:
        audit.log_action(None, "login_failed", details=f"username={username}",
                         ip=_client_ip(request))
        return RedirectResponse(url="/login?error=1", status_code=302)

    token = auth.create_session(user)
    audit.log_action(user, "login", ip=_client_ip(request))
    response = RedirectResponse(url=_home_url(user), status_code=302)
    response.set_cookie(
        auth.COOKIE_NAME, token,
        max_age=auth.SESSION_MAX_AGE,
        httponly=True, samesite="lax",
    )
    return response


@app.get("/logout")
async def logout(request: Request):
    user = auth.get_current_user(request)
    if user:
        audit.log_action(user, "logout", ip=_client_ip(request))
    auth.destroy_session(request)
    response = RedirectResponse(url="/login", status_code=302)
    response.delete_cookie(auth.COOKIE_NAME)
    return response


# ---------- Profile ----------
@app.get("/profile", response_class=HTMLResponse)
async def profile_page(request: Request, success: str = "", error: str = ""):
    user = auth.get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return _render(request, "profile.html",
                   {"success": success, "error": error}, user=user)


@app.post("/profile/password")
async def profile_change_password(request: Request):
    user = auth.get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    form = await request.form()
    current = form.get("current_password", "")
    new_pwd = form.get("new_password", "")
    confirm = form.get("confirm_password", "")

    if new_pwd != confirm:
        return RedirectResponse(url="/profile?error=Пароли+не+совпадают", status_code=302)
    if len(new_pwd) < 4:
        return RedirectResponse(url="/profile?error=Минимум+4+символа", status_code=302)

    u = db_users.get_by_id(user["id"])
    if not u or not auth.verify_password(current, u["password_hash"]):
        audit.log_action(user, "change_password_failed", ip=_client_ip(request))
        return RedirectResponse(url="/profile?error=Неверный+текущий+пароль",
                                status_code=302)

    db_users.update_password_by_id(user["id"], auth.hash_password(new_pwd))
    audit.log_action(user, "change_password", ip=_client_ip(request))
    return RedirectResponse(url="/profile?success=Пароль+изменён", status_code=302)


# ---------- Dashboard (owner: дашборд, master: личный) ----------
@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page(request: Request, error: str = "", period: str = "month"):
    user, redir = auth.check_access(request, ["owner", "manager", "master", "elena"])
    if redir:
        return redir
    role = user["role"]
    if role == "elena":
        return RedirectResponse(url="/bookings", status_code=302)
    if role == "manager":
        return RedirectResponse(url="/calendar", status_code=302)
    if role == "master":
        linked = user.get("linked_user_id")
        if not linked:
            return _render(request, "dashboard.html",
                           {"data": dashboard_api.get_owner_dashboard_data(),
                            "no_master_link": True, "access_error": error == "access"}, user=user)
        data = dashboard_api.get_master_period_detail(int(linked), period=period)
        return _render(request, "master_dashboard.html", {"data": data}, user=user)
    # owner получает расширенный дашборд
    data = dashboard_api.get_owner_dashboard_data()
    return _render(request, "dashboard.html",
                   {"data": data, "access_error": error == "access"}, user=user)

@app.get("/dashboard/revenue", response_class=HTMLResponse)
async def dashboard_revenue_page(request: Request, period: str = "month"):
    """Drill-down выручки: кто сколько и что делал за период."""
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    data = dashboard_api.get_revenue_drilldown(period=period)
    return _render(request, "dashboard_revenue.html", {"data": data}, user=user)


@app.get("/dashboard/master/{master_id}", response_class=HTMLResponse)
async def dashboard_master_detail_page(request: Request, master_id: int, period: str = "month"):
    """Детализация работ мастера за период (владелец/менеджер или сам мастер)."""
    user, redir = auth.check_access(request, ["owner", "master"])
    if redir:
        return redir
    if user["role"] == "master" and user.get("linked_user_id") != master_id:
        return RedirectResponse(url="/dashboard", status_code=302)
    data = dashboard_api.get_master_period_detail(master_id, period=period)
    if not data.get("master") and user["role"] != "master":
        return RedirectResponse(url="/dashboard", status_code=302)
    return _render(request, "dashboard_master_detail.html", {"data": data}, user=user)


# ---------- Analytics (расширенная) ----------
@app.get("/analytics", response_class=HTMLResponse)
async def analytics_page(request: Request):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    data = analytics_api.get_full_analytics()
    return _render(request, "analytics.html", {"data": data}, user=user)


@app.get("/analytics/export", response_class=HTMLResponse)
async def analytics_export(request: Request, period: str = "month"):
    """Экспорт Excel за период: day/week/month."""
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    from datetime import date, timedelta
    from services.export_service import export_bookings
    days_map = {"day": 1, "week": 7, "month": 30}
    days = days_map.get(period, 30)
    d_to = date.today()
    d_from = d_to - timedelta(days=days - 1)
    bio = export_bookings(d_from, d_to)
    fname = f"bookings_{d_from.strftime('%Y%m%d')}_{d_to.strftime('%Y%m%d')}.xlsx"
    tmp = os.path.join(tempfile.gettempdir(), fname)
    with open(tmp, "wb") as f:
        f.write(bio.getvalue())
    audit.log_action(user, "export_analytics", details=f"period={period}", ip=_client_ip(request))
    return FileResponse(tmp, filename=fname,
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------- Bookings ----------
@app.get("/bookings", response_class=HTMLResponse)
async def bookings_list(
    request: Request,
    date_from: str = "", date_to: str = "",
    status: str = "", master_id: str = "",
    search: str = "", page: int = 1,
):
    user, redir = auth.check_access(request, ["owner", "manager", "master", "elena"])
    if redir:
        return redir
    if user["role"] == "master":
        master_id = str(user.get("linked_user_id") or 0)
    # Елена видит все записи (без принудительного фильтра)
    # if user["role"] == "elena" and not status:
    #     status = "completed"
    data = bookings_api.list_bookings(
        date_from=date_from, date_to=date_to,
        status=status, master_id=master_id,
        search=search, page=page,
    )
    masters = bookings_api.get_all_masters() if user["role"] in ("owner", "manager") else []
    return _render(request, "bookings.html",
                   {"items": data["items"], "total": data["total"],
                    "page": data["page"], "pages": data["pages"],
                    "filters": data["filters"], "masters": masters,
                    "query_string": _query_string(data["filters"])},
                   user=user)


# ---------- Офлайн-запись (менеджер/владелец) ----------
@app.get("/bookings/offline", response_class=HTMLResponse)
async def offline_booking_page(request: Request, success: int = 0, error: str = ""):
    user, redir = auth.check_access(request, ["owner", "manager"])
    if redir:
        return redir
    from utils.schedule import available_dates, available_times
    dates = [d.isoformat() for d in available_dates()]
    masters = bookings_api.get_all_masters()
    err_map = {
        "slot": "Выбранное время уже занято.",
        "phone": "Укажите корректный телефон.",
        "name": "Укажите ФИО клиента.",
        "date": "Выберите дату и время.",
        "past": "Нельзя создать запись в прошедшее время.",
        "save": "Ошибка создания записи.",
    }
    return _render(request, "offline_booking.html", {
        "dates": dates, "masters": masters,
        "success": success == 1, "error": err_map.get(error, ""),
    }, user=user)


@app.get("/api/schedule/times")
async def schedule_times(request: Request, date: str = "", service: str = "Диагностика"):
    user = auth.get_current_user(request)
    if not user or user.get("role") not in ("owner", "manager"):
        return JSONResponse({"ok": False, "times": []}, status_code=403)
    try:
        from datetime import date as _d
        from utils.schedule import available_times
        d = _d.fromisoformat((date or "").strip())
        times = [t.strftime("%H:%M") for t in available_times(d, service or "Диагностика")]
        return JSONResponse({"ok": True, "times": times})
    except Exception:
        return JSONResponse({"ok": False, "times": []})


@app.post("/bookings/offline")
async def offline_booking_create(request: Request):
    user, redir = auth.check_access(request, ["owner", "manager"])
    if redir:
        return redir
    if not await _require_csrf(request):
        return RedirectResponse(url="/bookings/offline?error=csrf", status_code=302)
    form = await request.form()
    data = {k: v for k, v in form.items()}
    try:
        from datetime import date as _d
        from utils.validators import normalize_phone, parse_time
        from utils.schedule import service_duration
        from db import bookings as bookings_repo, clients as clients_repo
        full_name = (data.get("full_name") or "").strip()
        phone = normalize_phone(data.get("phone") or "")
        vehicle_type = (data.get("vehicle_type") or "").strip() or "Квадроцикл"
        vehicle_model = (data.get("vehicle_model") or "").strip() or ""
        vehicle_year = (data.get("vehicle_year") or "").strip() or ""
        service_type = (data.get("service_type") or "").strip() or "Диагностика"
        date_iso = (data.get("booking_date") or "").strip()
        time_str = (data.get("booking_time") or "").strip()
        comment = (data.get("comment") or "").strip() or "-"
        if not full_name:
            return RedirectResponse(url="/bookings/offline?error=name", status_code=302)
        if not phone:
            return RedirectResponse(url="/bookings/offline?error=phone", status_code=302)
        if not date_iso or not time_str:
            return RedirectResponse(url="/bookings/offline?error=date", status_code=302)
        dd = _d.fromisoformat(date_iso)
        tt = parse_time(time_str)
        if tt is None:
            return RedirectResponse(url="/bookings/offline?error=date", status_code=302)
        duration = service_duration(service_type)
        if bookings_repo.slot_conflicts(dd, tt, duration):
            return RedirectResponse(url="/bookings/offline?error=slot", status_code=302)
        # лимит: не более SERVICE_POSTS активных записей в день
        from config import SERVICE_POSTS
        from db.connection import _c as _dbc
        cnt = _dbc().execute(
            "SELECT COUNT(*) FROM bookings WHERE booking_date=? AND status IN ('confirmed','approved','in_progress')",
            (dd.isoformat(),)).fetchone()[0]
        if cnt >= SERVICE_POSTS:
            return RedirectResponse(url="/bookings/offline?error=slot", status_code=302)
        master_id = None
        master_name = None
        mid = (data.get("master_id") or "").strip()
        if mid.isdigit():
            from db import masters as masters_repo
            m = masters_repo.get_master(int(mid))
            if m:
                master_id = int(mid)
                master_name = m.get("name")
        bid = bookings_repo.create_offline_booking(
            phone=phone, full_name=full_name, vehicle_type=vehicle_type,
            service_type=service_type, d=dd, t=tt, duration_min=duration,
            comment=comment, vehicle_model=vehicle_model,
            master_id=master_id, master_name=master_name,
            vehicle_year=vehicle_year,
        )
        clients_repo.upsert_client(phone, full_name, vehicle_type, user_id=0, chat_id=None)
        try:
            _core_hook("hook_booking_created", bid, actor_type="web", channel="webapp")
            if master_id:
                _core_hook("hook_booking_confirmed", bid, actor_type="web", channel="webapp")
        except Exception:
            pass
        try:
            from webapp import web_notifications as wn
            wn.emit_for_owner("booking_offline", f"Офлайн-запись #{bid}", f"{full_name} · {dd.strftime('%d.%m.%Y')} {time_str}", booking_id=bid)
        except Exception:
            pass
        return RedirectResponse(url=f"/bookings/offline?success=1", status_code=302)
    except Exception as e:
        logging.exception(f"offline booking create failed: {e}")
        return RedirectResponse(url="/bookings/offline?error=save", status_code=302)
@app.get("/bookings/{bid}", response_class=HTMLResponse)
async def booking_view_page(request: Request, bid: int,
                            success: str = "", error: str = ""):
    """Просмотр записи (без редактирования)."""
    user, redir = auth.check_access(request, ["owner", "manager", "master", "elena"])
    if redir:
        return redir
    b = bookings_api.get_booking_full(bid)
    if not b:
        return RedirectResponse(url="/bookings", status_code=302)
    if user["role"] == "master" and b.get("master_id") != user.get("linked_user_id"):
        return RedirectResponse(url="/bookings", status_code=302)
    return _render(request, "booking_view.html",
                   {"b": b, "success": success == "1", "error": error},
                   user=user)


@app.get("/bookings/{bid}/edit", response_class=HTMLResponse)
async def booking_edit_page(request: Request, bid: int,
                            success: str = "", error: str = ""):
    user, redir = auth.check_access(request, ["owner", "manager", "master"])
    if redir:
        return redir
    b = bookings_api.get_booking_full(bid)
    if not b:
        return RedirectResponse(url="/bookings", status_code=302)
    if user["role"] == "master" and b.get("master_id") != user.get("linked_user_id"):
        return RedirectResponse(url="/bookings", status_code=302)
    masters = bookings_api.get_all_masters() if user["role"] != "master" else []
    return _render(request, "booking_edit.html",
                   {"b": b, "masters": masters,
                    "success": success == "1", "error": error,
                    "readonly": user["role"] == "master"},
                   user=user)


@app.post("/bookings/{bid}")
async def booking_save(request: Request, bid: int):
    """Сохраняет данные формы.

    Мастер может редактировать работы (прописью) и запчасти (артикулы), без цен.
    Владелец/менеджер правит каждую позицию и цену в таблицах.
    """
    user, redir = auth.check_access(request, ["owner", "manager", "master"])
    if redir:
        return redir

    b = bookings_api.get_booking_full(bid)
    if not b:
        return RedirectResponse(url="/bookings", status_code=302)
    if user["role"] == "master" and b.get("master_id") != user.get("linked_user_id"):
        return RedirectResponse(url="/bookings", status_code=302)

    form = await request.form()
    data = {k: form.get(k, "") for k in form.keys()}
    # per-item editable tables (owner/manager): keep multi-value arrays
    for key in ("work_name", "work_price", "part_article", "part_name", "part_qty", "part_price"):
        if key in form:
            try:
                data[key] = form.getlist(key)
            except Exception:
                pass

    result = bookings_api.update_booking(bid, data, actor_role=user["role"])

    if result["ok"]:
        audit.log_action(user, "update_booking", "booking", str(bid),
                         ip=_client_ip(request))

        b_fresh = bookings_api.get_booking_full(bid)

        # если запись завершена — актуализируем заказ-наряд (цены/работы/запчасти)
        try:
            if b_fresh and b_fresh.get("status") == "completed":
                from webapp import work_orders
                work_orders.ensure_work_order(bid, order_type="regular")
                try:
                    work_orders.ensure_work_order(bid, order_type="warranty")
                except Exception:
                    pass
        except Exception as e:
            logger.exception(f"[booking_save] work order error: {e}")

        try:
            from webapp import notifications

            extra_msg = "Изменены данные записи через веб-панель"
            if result.get("changed_work_parts"):
                extra_msg = "Мастер добавил/изменил работы и запчасти"
            notifications.schedule(
                notifications.notify_booking_action(
                    "update", user, b_fresh,
                    extra=extra_msg
                )
            )

            if result.get("master_changed") and result.get("master_id"):
                try:
                    web_notifications.emit_for_master(
                        result["master_id"], "booking_assigned",
                        f"Вам назначена запись #{bid}",
                        f"{b_fresh.get('full_name','—')} · {b_fresh.get('booking_date','')} {b_fresh.get('booking_time','')} · {b_fresh.get('service_type','')}",
                        booking_id=bid,
                    )
                except Exception:
                    pass
                from services.notification_service import notify, btn_open_booking
                notifications.schedule(
                    notify(
                        result["master_id"],
                        f"🛠 *Вам назначена запись* #{bid}\n"
                        f"📅 {b_fresh['booking_date']} в {b_fresh['booking_time']}\n"
                        f"👤 {b_fresh['full_name']}\n📞 {b_fresh['phone']}\n"
                        f"🚙 {b_fresh['vehicle_type']}"
                        f"{' (' + b_fresh['vehicle_model'] + ')' if b_fresh.get('vehicle_model') else ''}\n"
                        f"🔧 {b_fresh['service_type']}\n"
                        f"💬 {b_fresh.get('comment') or '(нет)'}",
                        btn_open_booking(bid),
                    )
                )
        except Exception as e:
            logger.exception(f"[booking_save] notify error: {e}")

        return RedirectResponse(url=f"/bookings/{bid}/edit?success=1", status_code=302)

    return RedirectResponse(url=f"/bookings/{bid}/edit?error={result['error']}",
                            status_code=302)


# ---------- Действия с записью ----------
@app.get("/bookings/{bid}/action/{act}")
async def booking_action(request: Request, bid: int, act: str):
    """Подтвердить / Начать / Завершить / Отменить запись."""
    user, redir = auth.check_access(request, ["owner", "manager", "master"])
    if redir:
        return redir
    b = bookings_api.get_booking_full(bid)
    if not b:
        return RedirectResponse(url="/bookings", status_code=302)
    if user["role"] == "master":
        if b.get("master_id") != user.get("linked_user_id"):
            return RedirectResponse(url="/bookings", status_code=302)
        if act not in ("start", "complete"):
            return RedirectResponse(url=f"/bookings/{bid}/edit", status_code=302)
    if not _check_csrf(request):
        return RedirectResponse(url="/dashboard?error=csrf", status_code=302)

    result = {"ok": False, "error": "Неизвестное действие"}
    if act == "confirm":
        result = bookings_api.confirm_booking(bid)
    elif act == "start":
        result = bookings_api.start_booking(bid)
    elif act == "complete":
        result = bookings_api.complete_booking(bid)
    elif act == "cancel":
        result = bookings_api.cancel_booking(bid)

    if result["ok"]:
        b_fresh = bookings_api.get_booking_full(bid)

        # при завершении ремонта автоматически формируем/обновляем заказ-наряд
        if act == "complete":
            try:
                from webapp import work_orders
                work_orders.ensure_work_order(bid, order_type="regular")
                try:
                    work_orders.ensure_work_order(bid, order_type="warranty")
                except Exception:
                    pass
            except Exception as e:
                logger.exception(f"[booking_action] work order error: {e}")

        try:
            from webapp import notifications
            notifications.schedule(
                notifications.notify_booking_action(act, user, b_fresh)
            )
        except Exception as e:
            logger.exception(f"[booking_action] notify error: {e}")

        audit.log_action(user, f"{act}_booking", "booking", str(bid),
                         ip=_client_ip(request))
        return RedirectResponse(url=f"/bookings/{bid}/edit?success=1", status_code=302)
    else:
        from urllib.parse import quote as _q
        return RedirectResponse(
            url=f"/bookings/{bid}/edit?error={_q(result['error'])}",
            status_code=302,
        )


@app.get("/bookings/{bid}/delete")
async def booking_delete(request: Request, bid: int):
    user, redir = auth.check_access(request, ["owner", "manager"])
    if redir:
        return redir
    if not _check_csrf(request):
        logger.warning(f"CSRF-подозрение: booking_delete bid={bid}")
        return RedirectResponse(url="/dashboard?error=csrf", status_code=302)
    result = bookings_api.delete_booking(bid)
    if result["ok"]:
        audit.log_action(user, "delete_booking", "booking", str(bid),
                         ip=_client_ip(request))
        return RedirectResponse(url="/bookings?deleted=1", status_code=302)
    return RedirectResponse(url=f"/bookings/{bid}/edit?error={result['error']}",
                            status_code=302)


# ---------- Work orders (заказ-наряды) ----------
@app.get("/bookings/{bid}/work-order")
async def booking_work_order(request: Request, bid: int, regenerate: int = 0, type: str = "regular"):
    """Скачивание заказ-наряда (Word-совместимый .doc/.docx), сформированного по записи."""
    user, redir = auth.check_access(request, ["owner", "manager", "elena"])
    if redir:
        return redir
    b = bookings_api.get_booking_full(bid)
    if not b:
        return RedirectResponse(url="/bookings", status_code=302)
    try:
        from webapp import work_orders
        otype = work_orders._norm_type(type)
        path = work_orders.get_work_order_path(bid, regenerate=bool(regenerate), order_type=otype)
    except Exception as e:
        logger.exception(f"[work_order] generate error: {e}")
        path = None
        otype = "regular"
    if not path:
        return RedirectResponse(url=f"/bookings/{bid}?error=Не+удалось+сформировать+заказ-наряд", status_code=302)
    audit.log_action(user, "view_work_order", "booking", str(bid), details=f"type={otype}", ip=_client_ip(request))
    from pathlib import Path as _Path
    ext = _Path(str(path)).suffix.lower()
    if ext == ".docx":
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        dl_ext = ".docx"
    else:
        media = "application/msword"
        dl_ext = ext if ext in (".doc", ".html") else ".doc"
    suffix = "zakaz_naryad_garantiya" if otype == "warranty" else "zakaz_naryad"
    fname = f"{suffix}_{bid}{dl_ext}"
    return FileResponse(str(path), filename=fname, media_type=media)


@app.get("/bookings/{bid}/work-order/generate")
async def booking_work_order_generate(request: Request, bid: int, type: str = "regular"):
    user, redir = auth.check_access(request, ["owner", "manager", "elena"])
    if redir:
        return redir
    b = bookings_api.get_booking_full(bid)
    if not b:
        return RedirectResponse(url="/bookings", status_code=302)
    try:
        from webapp import work_orders
        otype = work_orders._norm_type(type)
        work_orders.ensure_work_order(bid, order_type=otype)
        audit.log_action(user, "generate_work_order", "booking", str(bid), details=f"type={otype}", ip=_client_ip(request))
    except Exception as e:
        logger.exception(f"[work_order] generate error: {e}")
        return RedirectResponse(url=f"/bookings/{bid}?error=Ошибка+формирования+заказ-наряда", status_code=302)
    return RedirectResponse(url=f"/bookings/{bid}/work-order?regenerate=1&type={otype}", status_code=302)

# ---------- Clients ----------
@app.get("/clients", response_class=HTMLResponse)
async def clients_list(request: Request, search: str = "",
                       sort: str = "name", page: int = 1):
    user, redir = auth.check_access(request, ["owner", "manager"])
    if redir:
        return redir
    data = clients_api.list_clients(search=search, sort=sort, page=page)
    return _render(request, "clients.html",
                   {"items": data["items"], "total": data["total"],
                    "page": data["page"], "pages": data["pages"],
                    "filters": data["filters"],
                    "query_string": _query_string(data["filters"])},
                   user=user)


@app.get("/clients/export")
async def clients_export(request: Request):
    user, redir = auth.check_access(request, ["owner", "manager"])
    if redir:
        return redir
    try:
        from services.export_service import export_clients
        from datetime import date
        bio = export_clients()
        fname = f"clients_{date.today().strftime('%Y%m%d')}.xlsx"
        tmp = os.path.join(tempfile.gettempdir(), fname)
        with open(tmp, "wb") as f:
            f.write(bio.getvalue())
        audit.log_action(user, "export_clients", ip=_client_ip(request))
        return FileResponse(tmp, filename=fname,
                            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    except Exception as e:
        logger.exception(f"[clients_export] ошибка: {e}")
        return RedirectResponse(url="/clients", status_code=302)


@app.get("/clients/{phone}", response_class=HTMLResponse)
async def client_detail(request: Request, phone: str,
                        success: str = "", error: str = ""):
    user, redir = auth.check_access(request, ["owner", "manager"])
    if redir:
        return redir
    data = clients_api.get_client_detail(phone)
    if not data:
        return RedirectResponse(url="/clients", status_code=302)
    return _render(request, "client_detail.html",
                   {"client": data["client"], "bookings": data["bookings"],
                    "total_revenue": data["total_revenue"],
                    "bookings_count": data["bookings_count"],
                    "completed_count": data["completed_count"],
                    "success": success == "1", "error": error},
                   user=user)


@app.post("/clients/{phone}")
async def client_save(request: Request, phone: str):
    user, redir = auth.check_access(request, ["owner", "manager"])
    if redir:
        return redir
    form = await request.form()
    data = {k: form.get(k, "") for k in form.keys()}
    result = clients_api.update_client(phone, data)
    new_phone = (data.get("phone") or phone).strip() or phone
    if result["ok"]:
        audit.log_action(user, "update_client", "client", phone,
                         ip=_client_ip(request))
        return RedirectResponse(url=f"/clients/{new_phone}?success=1", status_code=302)
    return RedirectResponse(url=f"/clients/{phone}?error={result['error']}",
                            status_code=302)


@app.get("/clients/{phone}/delete")
async def client_delete(request: Request, phone: str):
    user, redir = auth.check_access(request, ["owner", "manager"])
    if redir:
        return redir
    if not _check_csrf(request):
        logger.warning(f"CSRF-подозрение: client_delete phone={phone}")
        return RedirectResponse(url="/dashboard?error=csrf", status_code=302)
    clients_api.delete_client(phone)
    audit.log_action(user, "delete_client", "client", phone, ip=_client_ip(request))
    return RedirectResponse(url="/clients?deleted=1", status_code=302)


@app.get("/clients/{phone}/deleteBookings")
async def client_delete_bookings(request: Request, phone: str):
    user, redir = auth.check_access(request, ["owner", "manager"])
    if redir:
        return redir
    if not _check_csrf(request):
        logger.warning(f"CSRF-подозрение: client_delete_bookings phone={phone}")
        return RedirectResponse(url="/dashboard?error=csrf", status_code=302)
    clients_api.delete_client_bookings(phone)
    audit.log_action(user, "delete_client_bookings", "client", phone,
                     ip=_client_ip(request))
    return RedirectResponse(url=f"/clients/{phone}?success=1", status_code=302)


# ---------- Masters ----------
@app.get("/masters", response_class=HTMLResponse)
async def masters_list(request: Request, success: str = "", error: str = ""):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    masters = masters_api.list_masters_with_stats()
    return _render(request, "masters.html",
                   {"masters": masters, "success": success == "1", "error": error},
                   user=user)


@app.post("/masters/add")
async def master_add(request: Request):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    form = await request.form()
    user_id_raw = (form.get("user_id") or "").strip()
    name = (form.get("name") or "").strip()
    phone = (form.get("phone") or "").strip()
    if not user_id_raw.isdigit():
        return RedirectResponse(url="/masters?error=ID+должен+быть+числом",
                                status_code=302)
    result = masters_api.add_master(int(user_id_raw), name, phone)
    if result["ok"]:
        audit.log_action(user, "add_master", "master", user_id_raw,
                         ip=_client_ip(request))
        return RedirectResponse(url="/masters?success=1", status_code=302)
    return RedirectResponse(url=f"/masters?error={result['error']}", status_code=302)


@app.get("/masters/{master_id}", response_class=HTMLResponse)
async def master_detail(request: Request, master_id: int, success: str = ""):
    user, redir = auth.check_access(request, ["owner", "master"])
    if redir:
        return redir
    if user["role"] == "master" and user.get("linked_user_id") != master_id:
        return RedirectResponse(url="/dashboard", status_code=302)
    data = masters_api.get_master_detail(master_id)
    if not data:
        return RedirectResponse(url="/dashboard", status_code=302)
    return _render(request, "master_detail.html",
                   {"master": data["master"], "earnings": data["earnings"],
                    "stats": data["stats"], "percent": data["percent"],
                    "success": success == "1",
                    "readonly": user["role"] == "master"},
                   user=user)


@app.post("/masters/{master_id}/update")
async def master_update(request: Request, master_id: int):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    form = await request.form()
    name = (form.get("name") or "").strip()
    phone = (form.get("phone") or "").strip()
    is_active = (form.get("is_active") or "1") == "1"
    result = masters_api.update_master(master_id, name, phone, is_active)
    if result["ok"]:
        audit.log_action(user, "update_master", "master", str(master_id),
                         ip=_client_ip(request))
        return RedirectResponse(url=f"/masters/{master_id}?success=1", status_code=302)
    return RedirectResponse(url=f"/masters/{master_id}?error={result['error']}", status_code=302)


@app.get("/masters/{master_id}/deactivate")
async def master_deactivate(request: Request, master_id: int):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    if not _check_csrf(request):
        logger.warning(f"CSRF-подозрение: master_deactivate id={master_id}")
        return RedirectResponse(url="/dashboard?error=csrf", status_code=302)
    masters_api.deactivate_master(master_id)
    audit.log_action(user, "deactivate_master", "master", str(master_id),
                     ip=_client_ip(request))
    return RedirectResponse(url="/masters?success=1", status_code=302)


@app.get("/masters/{master_id}/activate")
async def master_activate(request: Request, master_id: int):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    if not _check_csrf(request):
        logger.warning(f"CSRF-подозрение: master_activate id={master_id}")
        return RedirectResponse(url="/dashboard?error=csrf", status_code=302)
    masters_api.activate_master(master_id)
    audit.log_action(user, "activate_master", "master", str(master_id),
                     ip=_client_ip(request))
    return RedirectResponse(url="/masters?success=1", status_code=302)


@app.get("/masters/{master_id}/delete")
async def master_delete(request: Request, master_id: int):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    if not _check_csrf(request):
        logger.warning(f"CSRF-подозрение: master_delete id={master_id}")
        return RedirectResponse(url="/dashboard?error=csrf", status_code=302)
    masters_api.delete_master(master_id)
    audit.log_action(user, "delete_master", "master", str(master_id),
                     ip=_client_ip(request))
    return RedirectResponse(url="/masters?success=1", status_code=302)


# ---------- Catalog ----------
@app.get("/catalog/parts", response_class=HTMLResponse)
async def catalog_parts(request: Request, search: str = "", model: str = "",
                        sort: str = "name", page: int = 1):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    data = catalog_api.list_parts(search=search, model=model, sort=sort, page=page)
    models = catalog_api.all_part_models()
    return _render(request, "catalog_parts.html",
                   {"items": data["items"], "total": data["total"],
                    "page": data["page"], "pages": data["pages"],
                    "filters": data["filters"], "models": models,
                    "query_string": _query_string(data["filters"])},
                   user=user)


@app.get("/catalog/parts/new", response_class=HTMLResponse)
async def part_new_page(request: Request, error: str = ""):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    return _render(request, "part_new.html", {"error": error}, user=user)


@app.post("/catalog/parts/new")
async def part_new_submit(request: Request):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    form = await request.form()
    data = {k: form.get(k, "") for k in form.keys()}
    result = catalog_api.create_part(data)
    if result["ok"]:
        audit.log_action(user, "create_part", "part", (data.get("article") or "").strip(), ip=_client_ip(request))
        return RedirectResponse(url="/catalog/parts", status_code=302)
    return _render(request, "part_new.html", {"error": result.get("error", "Ошибка"), "form": data}, user=user)


@app.get("/catalog/parts/{article}", response_class=HTMLResponse)
async def part_edit(request: Request, article: str,
                    success: str = "", error: str = ""):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    p = catalog_api.get_part(article)
    if not p:
        return RedirectResponse(url="/catalog/parts", status_code=302)
    return _render(request, "part_edit.html",
                   {"p": p, "success": success == "1", "error": error},
                   user=user)


@app.post("/catalog/parts/{article}")
async def part_save(request: Request, article: str):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    form = await request.form()
    data = {k: form.get(k, "") for k in form.keys()}
    result = catalog_api.update_part(article, data)
    if result["ok"]:
        audit.log_action(user, "update_part", "part", article,
                         ip=_client_ip(request))
        return RedirectResponse(url=f"/catalog/parts/{article}?success=1",
                                status_code=302)
    return RedirectResponse(url=f"/catalog/parts/{article}?error={result['error']}",
                            status_code=302)


@app.get("/catalog/parts/{article}/delete")
async def part_delete(request: Request, article: str):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    if not _check_csrf(request):
        logger.warning(f"CSRF-подозрение: part_delete article={article}")
        return RedirectResponse(url="/dashboard?error=csrf", status_code=302)
    catalog_api.delete_part(article)
    audit.log_action(user, "delete_part", "part", article, ip=_client_ip(request))
    return RedirectResponse(url="/catalog/parts", status_code=302)


@app.get("/catalog/works", response_class=HTMLResponse)
async def catalog_works(request: Request, search: str = "", model: str = "",
                        sort: str = "name", page: int = 1):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    data = catalog_api.list_works(search=search, model=model, sort=sort, page=page)
    models = catalog_api.all_work_models()
    return _render(request, "catalog_works.html",
                   {"items": data["items"], "total": data["total"],
                    "page": data["page"], "pages": data["pages"],
                    "filters": data["filters"], "models": models,
                    "query_string": _query_string(data["filters"])},
                   user=user)


@app.get("/catalog/works/new", response_class=HTMLResponse)
async def work_new_page(request: Request, error: str = ""):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    return _render(request, "work_new.html", {"error": error}, user=user)


@app.post("/catalog/works/new")
async def work_new_submit(request: Request):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    form = await request.form()
    data = {k: form.get(k, "") for k in form.keys()}
    result = catalog_api.create_work(data)
    if result["ok"]:
        audit.log_action(user, "create_work", "work", (data.get("name") or "").strip()[:50], ip=_client_ip(request))
        return RedirectResponse(url="/catalog/works", status_code=302)
    return _render(request, "work_new.html", {"error": result.get("error", "Ошибка"), "form": data}, user=user)


@app.get("/catalog/works/{code}", response_class=HTMLResponse)
async def work_edit(request: Request, code: str,
                    success: str = "", error: str = ""):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    w = catalog_api.get_work(code)
    if not w:
        return RedirectResponse(url="/catalog/works", status_code=302)
    return _render(request, "work_edit.html",
                   {"w": w, "success": success == "1", "error": error},
                   user=user)


@app.post("/catalog/works/{code}")
async def work_save(request: Request, code: str):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    form = await request.form()
    data = {k: form.get(k, "") for k in form.keys()}
    result = catalog_api.update_work(code, data)
    if result["ok"]:
        audit.log_action(user, "update_work", "work", code[:50],
                         ip=_client_ip(request))
        return RedirectResponse(url=f"/catalog/works/{code}?success=1",
                                status_code=302)
    return RedirectResponse(url=f"/catalog/works/{code}?error={result['error']}",
                            status_code=302)


@app.get("/catalog/works/{code}/delete")
async def work_delete(request: Request, code: str):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    if not _check_csrf(request):
        logger.warning(f"CSRF-подозрение: work_delete code={code}")
        return RedirectResponse(url="/dashboard?error=csrf", status_code=302)
    catalog_api.delete_work(code)
    audit.log_action(user, "delete_work", "work", code[:50],
                     ip=_client_ip(request))
    return RedirectResponse(url="/catalog/works", status_code=302)


@app.get("/catalog", response_class=HTMLResponse)
async def catalog_root(request: Request):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    return RedirectResponse(url="/catalog/parts", status_code=302)


# ---------- Users ----------
@app.get("/users", response_class=HTMLResponse)
async def users_list(request: Request, success: str = "", error: str = ""):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    users = db_users.list_users()
    return _render(request, "users.html",
                   {"users": users, "success": success == "1", "error": error},
                   user=user)


@app.get("/users/new", response_class=HTMLResponse)
async def user_new_page(request: Request, error: str = ""):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    return _render(request, "user_new.html", {"error": error}, user=user)


@app.post("/users/new")
async def user_new_submit(request: Request):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    form = await request.form()
    username = (form.get("username") or "").strip().lower()
    password = form.get("password") or ""
    role = (form.get("role") or "").strip().lower()
    linked_raw = (form.get("linked_user_id") or "").strip()

    if not username or len(username) < 3:
        return RedirectResponse(url="/users/new?error=Логин+минимум+3+символа", status_code=302)
    if len(password) < 4:
        return RedirectResponse(url="/users/new?error=Пароль+минимум+4+символа", status_code=302)
    if role not in ("owner", "manager", "master", "elena"):
        return RedirectResponse(url="/users/new?error=Неверная+роль", status_code=302)
    if db_users.get_by_username(username):
        return RedirectResponse(url="/users/new?error=Логин+занят", status_code=302)

    linked = int(linked_raw) if linked_raw.isdigit() else None
    if role == "master" and not linked:
        return RedirectResponse(url="/users/new?error=Мастеру+нужен+user_id", status_code=302)
    if role == "master":
        master_name = (form.get("master_name") or "").strip()
        if not master_name:
            return RedirectResponse(url="/users/new?error=Мастеру+нужны+имя+и+фамилия", status_code=302)
        master_phone = (form.get("master_phone") or "").strip()
    if role != "master":
        linked = None

    db_users.create(username, auth.hash_password(password), role, linked)
    if role == "master":
        from db import masters as masters_repo
        masters_repo.add_master(linked, master_name, master_phone)
    audit.log_action(user, "create_user", "user", username,
                     details=f"role={role}", ip=_client_ip(request))
    return RedirectResponse(url="/users?success=1", status_code=302)


@app.get("/users/{uid}", response_class=HTMLResponse)
async def user_edit_page(request: Request, uid: int,
                         success: str = "", error: str = ""):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    u = db_users.get_by_id(uid)
    if not u:
        return RedirectResponse(url="/users", status_code=302)
    return _render(request, "user_edit.html",
                   {"u": u, "success": success, "error": error},
                   user=user)


@app.post("/users/{uid}")
async def user_edit_submit(request: Request, uid: int):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    u = db_users.get_by_id(uid)
    if not u:
        return RedirectResponse(url="/users", status_code=302)

    form = await request.form()
    role = (form.get("role") or "").strip().lower()
    linked_raw = (form.get("linked_user_id") or "").strip()
    is_active = (form.get("is_active") or "1") == "1"

    if role not in ("owner", "manager", "master", "elena"):
        return RedirectResponse(url=f"/users/{uid}?error=Неверная+роль", status_code=302)


    if u["role"] == "owner" and role != "owner":
        if db_users.count_owners(exclude_id=uid) == 0:
            return RedirectResponse(
                url=f"/users/{uid}?error=Нельзя+убрать+последнего+владельца",
                status_code=302
            )
    if u["role"] == "owner" and not is_active:
        if db_users.count_owners(exclude_id=uid) == 0:
            return RedirectResponse(
                url=f"/users/{uid}?error=Нельзя+отключить+последнего+владельца",
                status_code=302
            )

    linked = int(linked_raw) if linked_raw.isdigit() else None
    if role == "master" and not linked:
        return RedirectResponse(url=f"/users/{uid}?error=Мастеру+нужен+user_id", status_code=302)
    if role != "master":
        linked = None


    db_users.update_user(uid, role, linked, is_active)
    audit.log_action(user, "update_user", "user", u["username"],
                     details=f"role={role}, active={is_active}",
                     ip=_client_ip(request))
    return RedirectResponse(url=f"/users/{uid}?success=Сохранено", status_code=302)


@app.get("/users/{uid}/delete")
async def user_delete(request: Request, uid: int):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    if not _check_csrf(request):
        logger.warning(f"CSRF-подозрение: user_delete uid={uid}")
        return RedirectResponse(url="/dashboard?error=csrf", status_code=302)
    if uid == user["id"]:
        return RedirectResponse(url="/users?error=Нельзя+удалить+себя",
                                status_code=302)
    u = db_users.get_by_id(uid)
    if not u:
        return RedirectResponse(url="/users", status_code=302)
    if u["role"] == "owner" and db_users.count_owners(exclude_id=uid) == 0:
        return RedirectResponse(
            url="/users?error=Нельзя+удалить+последнего+владельца",
            status_code=302
        )
    db_users.delete_by_id(uid)
    audit.log_action(user, "delete_user", "user", u["username"],
                     ip=_client_ip(request))
    return RedirectResponse(url="/users?success=1", status_code=302)


# ---------- Audit ----------
@app.get("/audit", response_class=HTMLResponse)
async def audit_page(
    request: Request,
    username: str = "", action: str = "",
    date_from: str = "", date_to: str = "",
    page: int = 1,
):
    user, redir = auth.check_access(request, ["owner"])
    if redir:
        return redir
    data = audit.list_actions(
        username=username, action=action,
        date_from=date_from, date_to=date_to,
        page=page,
    )
    return _render(request, "audit.html",
                   {"items": data["items"], "total": data["total"],
                    "page": data["page"], "pages": data["pages"],
                    "filters": data["filters"],
                    "usernames": audit.list_unique_usernames(),
                    "actions": audit.list_unique_actions(),
                    "query_string": _query_string(data["filters"])},
                   user=user)
# ---------- Web notifications (polling for in-browser sound alerts) ----------
@app.get("/api/notifications")
async def api_notifications(request: Request, since_id: int = 0):
    user = auth.get_current_user(request)
    if not user:
        return {"items": [], "last_id": since_id}
    try:
        items = web_notifications.fetch_for_user(user, since_id=since_id, limit=50)
        last_id = items[-1]["id"] if items else since_id
        return {"items": items, "last_id": last_id}
    except Exception as e:
        logger.exception(f"[api_notifications] error: {e}")
        return {"items": [], "last_id": since_id}


# ---------- Календарь (менеджер/владелец) ----------
@app.get("/calendar", response_class=HTMLResponse)
async def calendar_page(request: Request, days: int = 30):
    user, redir = auth.check_access(request, ["owner", "manager"])
    if redir:
        return redir
    try:
        days = max(1, min(int(days or 30), 90))
    except Exception:
        days = 30
    from datetime import date, timedelta
    from db import bookings as bookings_repo
    today = date.today()
    end = today + timedelta(days=days)
    # future bookings (including today)
    rows = bookings_repo._c().execute(
        """SELECT * FROM bookings
           WHERE booking_date >= ? AND booking_date <= ?
             AND status IN ('confirmed','approved','in_progress')
           ORDER BY booking_date, booking_time""",
        (today.isoformat(), end.isoformat())
    ).fetchall()
    items = [dict(r) for r in rows]
    # group by date
    by_date = {}
    for b in items:
        by_date.setdefault(b.get("booking_date"), []).append(b)
    groups = []
    d = today
    while d <= end:
        ds = d.isoformat()
        from utils.schedule import day_status_icon, day_clickable
        groups.append({
            "date": ds,
            "date_display": d.strftime("%d.%m.%Y"),
            "items": by_date.get(ds, []),
            "day_icon": day_status_icon(d),
            "clickable": day_clickable(d, user.get("role") if user else None),
        })
        d += timedelta(days=1)
    return _render(request, "calendar.html", {"groups": groups, "days": days, "today": today.isoformat()}, user=user)
