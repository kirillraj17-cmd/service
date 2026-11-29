"""API для работы с записями."""
from datetime import date, datetime
import re

from db.connection import _c
from db import bookings as bookings_repo
from db import masters as masters_repo
from db import parts as parts_repo


PER_PAGE = 30


def list_bookings(
    date_from: str = "",
    date_to: str = "",
    status: str = "",
    master_id: str = "",
    search: str = "",
    page: int = 1,
) -> dict:
    """Возвращает {items, total, page, pages, filters}."""
    sql = "SELECT * FROM bookings WHERE 1=1"
    params = []

    if date_from:
        sql += " AND booking_date >= ?"
        params.append(date_from)
    if date_to:
        sql += " AND booking_date <= ?"
        params.append(date_to)
    if status:
        sql += " AND status = ?"
        params.append(status)
    if master_id and master_id.isdigit():
        sql += " AND master_id = ?"
        params.append(int(master_id))
    if search:
        sql += " AND (full_name LIKE ? OR phone LIKE ? OR CAST(id AS TEXT) LIKE ?)"
        s = f"%{search}%"
        params.extend([s, s, s])

    sql += " ORDER BY booking_date DESC, booking_time DESC"

    count_sql = sql.replace("SELECT *", "SELECT COUNT(*) AS n", 1)
    total = _c().execute(count_sql, params).fetchone()["n"]
    pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
    page = max(1, min(page, pages))

    sql += " LIMIT ? OFFSET ?"
    params.extend([PER_PAGE, (page - 1) * PER_PAGE])
    rows = _c().execute(sql, params).fetchall()

    return {
        "items": [dict(r) for r in rows],
        "total": total,
        "page": page,
        "pages": pages,
        "filters": {
            "date_from": date_from,
            "date_to": date_to,
            "status": status,
            "master_id": master_id,
            "search": search,
        },
    }


def _split_items_text(text: str) -> list[str]:
    if not text or str(text).strip() in ("", "-"):
        return []
    tokens = [t.strip() for t in re.split(r"[;,\n]+", str(text)) if t.strip()]
    # drop pure separators
    return [t for t in tokens if t and t != "-"]


def _fmt_date_dmy(value: str | None) -> str:
    s = (value or "").strip()
    if not s:
        return ""
    if re.match(r"^\d{2}\.\d{2}\.\d{4}$", s):
        return s
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").strftime("%d.%m.%Y")
    except Exception:
        return s


def _fmt_date_iso(value: str | None) -> str:
    s = (value or "").strip()
    if not s:
        return ""
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return s
    m = re.match(r"^(\d{2})\.(\d{2})\.(\d{4})$", s)
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").strftime("%Y-%m-%d")
    except Exception:
        return s


def _is_cfmoto_vehicle(b: dict) -> bool:
    text = f"{b.get('vehicle_type') or ''} {b.get('vehicle_model') or ''}".lower()
    return "cfmoto" in text or "cf moto" in text or "cf-moto" in text


def _default_hour_rate(b: dict) -> int:
    return 3000 if _is_cfmoto_vehicle(b) else 3700


def _work_items_from_text(work_text: str, b: dict | None = None) -> list[dict]:
    items = []
    rate = _default_hour_rate(b or {})
    for name in _split_items_text(work_text):
        items.append({"name": name, "price": 0, "code": "", "norm_hours": 0.0, "hour_rate": rate})
    return items


def _part_items_from_text(parts_text: str) -> list[dict]:
    if not parts_text or parts_text.strip() in ("", "-"):
        return []
    tokens = [t.strip() for t in re.split(r"[;,\n]+", parts_text) if t.strip()]
    items = []
    for tok in tokens:
        qty = 1
        art = tok
        m = re.match(r"^(?P<art>.+?)(?:\s*[xX\*]\s*(?P<q>\d+))$", tok)
        if m:
            art = m.group("art").strip()
            try:
                qty = int(m.group("q") or 1)
            except Exception:
                qty = 1
        p = parts_repo.get_part(art)
        if p:
            price = int(p.get("price") or 0)
            items.append({
                "article": art,
                "name": p.get("name") or "",
                "price": price,
                "qty": qty,
                "sum": price * qty,
                "found": True,
            })
        else:
            items.append({"article": art, "name": "", "price": 0, "qty": qty, "sum": 0, "found": False})
    return items


def get_booking_full(bid: int) -> dict | None:
    """Возвращает запись или None, с построчными работами/запчастями для редактирования цен."""
    b = bookings_repo.get_booking(bid)
    if not b:
        return None
    parts_text = b.get("parts_used") or ""
    work_text = b.get("work_done") or ""

    # parts: prefer stored line items, fallback to parsed text (catalog-priced)
    part_rows = bookings_repo.get_booking_parts(bid)
    if part_rows:
        part_line_items = []
        for r in part_rows:
            stored_price = int(r.get("price") or 0)
            art = r.get("article") or ""
            cat = parts_repo.get_part(art)
            cat_price = int((cat or {}).get("price") or 0)
            name = (r.get("name") or "").strip() or (cat.get("name") if cat else "") or ""
            # если цена не проставлена владельцем, но есть в каталоге — подставляем из каталога (можно скорректировать)
            price = stored_price if stored_price > 0 else cat_price
            qty = int(r.get("qty") or 1)
            part_line_items.append({
                "article": art,
                "name": name,
                "price": price,
                "qty": qty,
                "sum": price * qty,
                "found": bool(cat),
            })
    else:
        part_line_items = _part_items_from_text(parts_text)

    # works: prefer stored line items, fallback to parsed text lines
    work_rows = bookings_repo.get_booking_works(bid)
    default_rate = _default_hour_rate(b)
    if work_rows:
        work_items = []
        for r in work_rows:
            hr = int(r.get("hour_rate") or 0) or default_rate
            pr = int(r.get("price") or 0)
            nh = round(pr / hr, 3) if pr > 0 and hr > 0 else 0.0
            work_items.append({
                "name": r.get("name") or "",
                "price": pr,
                "code": r.get("code") or "",
                "norm_hours": nh,
                "hour_rate": hr,
            })
    else:
        work_items = _work_items_from_text(work_text, b)

    b["parts_items"] = part_line_items  # backward compat for any old usage
    b["part_line_items"] = part_line_items
    b["work_items"] = work_items
    b["parts_catalog_sum"] = sum(i.get("sum", 0) for i in part_line_items)
    b["work_items_sum"] = sum(int(i.get("price") or 0) for i in work_items)
    b["is_cfmoto"] = _is_cfmoto_vehicle(b)
    b["default_hour_rate"] = default_rate
    b["is_warranty"] = 1 if b.get("is_warranty") in (1, "1", True, "true", "on", "да", "Да") else 0
    b["vehicle_year"] = (b.get("vehicle_year") or "").strip() or ""
    b["work_order_open_date_display"] = _fmt_date_dmy(b.get("work_order_open_date")) or _fmt_date_dmy(b.get("booking_date"))
    b["work_order_close_date_display"] = _fmt_date_dmy(b.get("work_order_close_date")) or (_fmt_date_dmy((b.get("completed_at") or "")[:10]) if b.get("status") == "completed" else "")
    b["booking_date_display"] = _fmt_date_dmy(b.get("booking_date"))
    # CFMOTO enrichment (suggestions/fill blanks for work order/client view)
    try:
        from webapp import cfmoto_data
        b = cfmoto_data.apply_to_booking(b)
    except Exception:
        b["cfmoto_info"] = None
    b["is_warranty"] = 1 if b.get("is_warranty") in (1, "1", True, "true", "on", "да", "Да") else 0
    b["vehicle_year"] = (b.get("vehicle_year") or "").strip() or ""
    return b


def _resolve_parts_info(parts_text: str) -> list[dict]:
    return _part_items_from_text(parts_text)


def calc_parts_total(parts_text: str) -> int:
    return sum(i["sum"] for i in _resolve_parts_info(parts_text))


def get_all_masters() -> list[dict]:
    """Список мастеров для dropdown."""
    return masters_repo.list_masters(active_only=True)


def _listish(v):
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return list(v)
    return [v]


def _to_float(v) -> float:
    if v is None:
        return 0.0
    s = str(v).strip().replace(" ", "").replace(",", ".")
    if not s:
        return 0.0
    try:
        return float(s)
    except (ValueError, TypeError):
        return 0.0


def _parse_work_items_from_data(data: dict, b: dict | None = None):
    names = _listish(data.get("work_name"))
    prices = _listish(data.get("work_price"))
    rates = _listish(data.get("work_hour_rate"))
    default_rate = _default_hour_rate(b or {})
    items = []
    for i, name in enumerate(names):
        nm = (str(name) or "").strip()
        if not nm:
            continue
        hr = _to_int(rates[i] if i < len(rates) else 0) or default_rate
        pr = _to_int(prices[i] if i < len(prices) else "")
        nh = round(pr / hr, 3) if pr > 0 and hr > 0 else 0.0
        items.append({"name": nm, "price": pr, "code": nm[:50], "norm_hours": nh, "hour_rate": hr})
    return items


def _parse_part_items_from_data(data: dict):
    arts = _listish(data.get("part_article"))
    names = _listish(data.get("part_name"))
    qtys = _listish(data.get("part_qty"))
    prices = _listish(data.get("part_price"))
    items = []
    for i, art in enumerate(arts):
        a = (str(art) or "").strip()
        if not a:
            continue
        nm = (str(names[i]) if i < len(names) else "").strip()
        # подтянем имя из каталога если пустое
        cat = parts_repo.get_part(a)
        if not nm and cat:
            nm = cat.get("name") or ""
        qty = _to_int(qtys[i] if i < len(qtys) else 1) or 1
        if qty <= 0:
            qty = 1
        pr = _to_int(prices[i] if i < len(prices) else (cat.get("price") if cat else 0))
        items.append({"article": a, "name": nm, "qty": qty, "price": pr})
    return items


def _sync_text_from_items(work_items, part_items):
    work_done = ", ".join([i["name"] for i in work_items]) if work_items else "-"
    if part_items:
        parts = []
        for i in part_items:
            a = i["article"]
            q = int(i.get("qty") or 1)
            parts.append(f"{a} x{q}" if q > 1 else a)
        parts_used = ", ".join(parts)
    else:
        parts_used = "-"
    return work_done, parts_used


def update_booking(bid: int, data: dict, actor_role: str = "owner") -> dict:
    """Обновляет запись.

    actor_role: owner|manager|master.
    Мастер: меняет только текст работ/запчастей/пробег/комментарий (без цен) — построчные таблицы цен не трогаем.
    Владелец/менеджер: редактирует всё, включая построчные таблицы работ и запчастей с ценой каждой позиции.
    """
    b = bookings_repo.get_booking(bid)
    if not b:
        return {"ok": False, "error": "Запись не найдена",
                "master_changed": False, "master_id": None, "master_name": None}

    try:
        if actor_role == "master":
            old_work = (b.get("work_done") or "").strip()
            old_parts = (b.get("parts_used") or "").strip()
            work_done = (data.get("work_done") or "").strip() or "-"
            parts_used = (data.get("parts_used") or "").strip() or "-"
            mileage_raw = (data.get("mileage") or "").strip()
            mileage = int(mileage_raw) if mileage_raw.isdigit() else b.get("mileage")
            comment = (data.get("comment") or "").strip() or b.get("comment") or "-"
            vin = (data.get("vin") or "").strip() or b.get("vin") or None
            engine_no = (data.get("engine_no") or "").strip() or b.get("engine_no") or None
            vehicle_model = (data.get("vehicle_model") or "").strip() or b.get("vehicle_model") or None
            vehicle_year = (data.get("vehicle_year") or "").strip() or b.get("vehicle_year") or None
            payment_form = b.get("payment_form") or None
            is_warranty = b.get("is_warranty") or 0
            _c().execute("""
                UPDATE bookings SET work_done=?, parts_used=?, mileage=?, comment=?,
                    vin=?, engine_no=?, vehicle_model=?, vehicle_year=?, payment_form=?, is_warranty=?
                WHERE id=?
            """, (work_done, parts_used, mileage, comment, vin, engine_no, vehicle_model, vehicle_year, payment_form, int(is_warranty or 0), bid))
            _c().commit()
            # мастер меняет текст -> пересоберём построчные строки (цены 0/по каталогу) чтобы владелец видел актуальный состав
            try:
                b_cur = get_booking_full(bid) or b
                new_work_items = _work_items_from_text(work_done, b_cur)
                new_part_items = _part_items_from_text(parts_used)
                bookings_repo.replace_booking_works(bid, new_work_items)
                bookings_repo.replace_booking_parts(bid, new_part_items)
                # итоги цен не трогаем (мастер не выставляет) — владелец проставит
            except Exception:
                pass
            changed_work_parts = ((work_done or "").strip() != old_work) or ((parts_used or "").strip() != old_parts)
            return {"ok": True, "error": "", "master_changed": False, "master_id": b.get("master_id"), "master_name": b.get("master_name"), "changed_work_parts": changed_work_parts}

        full_name = (data.get("full_name") or "").strip() or b["full_name"]
        phone = (data.get("phone") or "").strip() or b["phone"]
        vehicle_type = (data.get("vehicle_type") or "").strip() or b["vehicle_type"]
        vehicle_model = (data.get("vehicle_model") or "").strip() or b.get("vehicle_model") or ""
        vehicle_year = (data.get("vehicle_year") or "").strip() or b.get("vehicle_year") or ""
        vin = (data.get("vin") or "").strip() or None
        engine_no = (data.get("engine_no") or "").strip() or None
        payment_form_in = (data.get("payment_form") or "").strip()
        if actor_role == "owner":
            payment_form = payment_form_in or None
            is_warranty = 1 if str(data.get("is_warranty") or "").strip().lower() in ("1","true","on","yes","да","yes") or data.get("is_warranty") in (1, True) else 0
        else:
            payment_form = b.get("payment_form") or None
            is_warranty = 1 if b.get("is_warranty") else 0
        service_type = (data.get("service_type") or "").strip() or b["service_type"]
        booking_date = (data.get("booking_date") or "").strip() or b["booking_date"]
        booking_time = (data.get("booking_time") or "").strip() or b["booking_time"]
        status = (data.get("status") or "").strip() or b["status"]
        comment = (data.get("comment") or "").strip() or "-"
        manager_comment = (data.get("manager_comment") or "").strip() or None
        mileage_raw = (data.get("mileage") or "").strip()
        mileage = int(mileage_raw) if mileage_raw.isdigit() else None
        wo_open_raw = (data.get("work_order_open_date") or "").strip()
        wo_close_raw = (data.get("work_order_close_date") or "").strip()
        work_order_open_date = _fmt_date_iso(wo_open_raw) or b.get("work_order_open_date") or _fmt_date_iso(booking_date)
        if wo_close_raw:
            work_order_close_date = _fmt_date_iso(wo_close_raw)
        elif status == "completed":
            work_order_close_date = b.get("work_order_close_date") or datetime.now().strftime("%Y-%m-%d")
        else:
            work_order_close_date = b.get("work_order_close_date") or None

        b_ctx = dict(b)
        b_ctx.update({"vehicle_type": vehicle_type, "vehicle_model": vehicle_model})

        # --- построчные работы/запчасти (владелец может редактировать всё, включая цену каждой позиции) ---
        has_item_arrays = ("work_name" in data) or ("part_article" in data)
        if has_item_arrays:
            work_items = _parse_work_items_from_data(data, b_ctx)
            part_items = _parse_part_items_from_data(data)
            # если массивы пришли пустыми, но есть текстовые поля — пробуем из текста
            if not work_items:
                work_items = _work_items_from_text((data.get("work_done") or "").strip() or "-", b_ctx)
            if not part_items:
                part_items = _part_items_from_text((data.get("parts_used") or "").strip() or "-")
            bookings_repo.replace_booking_works(bid, work_items)
            bookings_repo.replace_booking_parts(bid, part_items)
            work_done, parts_used = _sync_text_from_items(work_items, part_items)
            # итоги = суммы по строкам (каждую цену владелец задал/отредактировал в таблице)
            price_service = sum(int(i.get("price") or 0) for i in work_items)
            price_parts = sum(int(i.get("price") or 0) * int(i.get("qty") or 1) for i in part_items)
        else:
            # fallback: старая форма (тексты + общие суммы)
            work_done = (data.get("work_done") or "").strip() or "-"
            parts_used = (data.get("parts_used") or "").strip() or "-"
            price_service = _to_int(data.get("price_service"))
            catalog_parts_total = calc_parts_total(parts_used)
            parts_raw = (data.get("price_parts") or "").strip()
            price_parts = catalog_parts_total if parts_raw == "" else _to_int(parts_raw)

        # ---- МАСТЕР ----
        old_master_id = b.get("master_id")

        master_id = None
        master_name = None
        mid_raw = (data.get("master_id") or "").strip()
        if mid_raw.isdigit():
            mid = int(mid_raw)
            m = masters_repo.get_master(mid)
            if m:
                master_id = mid
                master_name = m["name"]

        master_changed = bool(master_id and master_id != old_master_id)

        _c().execute("""
            UPDATE bookings SET
                full_name = ?, phone = ?, vehicle_type = ?, vehicle_model = ?, vehicle_year = ?,
                vin = ?, engine_no = ?, payment_form = ?, is_warranty = ?,
                service_type = ?, booking_date = ?, booking_time = ?,
                status = ?, comment = ?, manager_comment = ?,
                work_done = ?, parts_used = ?, mileage = ?,
                price_service = ?, price_parts = ?,
                master_id = ?, master_name = ?,
                work_order_open_date = ?, work_order_close_date = ?
            WHERE id = ?
        """, (
            full_name, phone, vehicle_type, vehicle_model, vehicle_year,
            vin, engine_no, payment_form, int(is_warranty or 0),
            service_type, booking_date, booking_time, status,
            comment, manager_comment, work_done, parts_used,
            mileage, price_service, price_parts,
            master_id, master_name,
            work_order_open_date, work_order_close_date, bid,
        ))
        _c().commit()

        return {
            "ok": True,
            "error": "",
            "master_changed": master_changed,
            "master_id": master_id,
            "master_name": master_name,
        }
    except Exception as e:
        return {
            "ok": False, "error": str(e),
            "master_changed": False, "master_id": None, "master_name": None,
        }


def delete_booking(bid: int) -> dict:
    """Удаляет запись."""
    try:
        _c().execute("DELETE FROM booking_works WHERE booking_id=?", (bid,))
        _c().execute("DELETE FROM booking_parts WHERE booking_id=?", (bid,))
        _c().execute("DELETE FROM bookings WHERE id=?", (bid,))
        _c().commit()
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ---------- Действия над записью ----------

def confirm_booking(bid: int) -> dict:
    try:
        b = bookings_repo.get_booking(bid)
        if not b:
            return {"ok": False, "error": "Не найдена"}
        bookings_repo.set_status(bid, "approved")
        try:
            from core.infrastructure.adapters.legacy_sync_hook import hook_booking_confirmed
            hook_booking_confirmed(bid, actor_type="web", channel="webapp")
        except Exception:
            pass
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def start_booking(bid: int) -> dict:
    try:
        b = bookings_repo.get_booking(bid)
        if not b:
            return {"ok": False, "error": "Не найдена"}
        if b["status"] not in ("approved", "confirmed"):
            return {"ok": False, "error": f"Нельзя начать из статуса {b['status']}"}
        bookings_repo.set_status(bid, "in_progress")
        try:
            from core.infrastructure.adapters.legacy_sync_hook import hook_booking_started
            hook_booking_started(bid, actor_type="web", channel="webapp")
        except Exception:
            pass
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def _prices_ready_for_completion(bid: int) -> tuple[bool, str]:
    """Проверяет, что по всем работам и запчастям записи выставлены цены (> 0) и указана форма оплаты."""
    b = get_booking_full(bid)
    if not b:
        return False, "Запись не найдена"
    work_items = b.get("work_items") or []
    part_items = b.get("part_line_items") or b.get("parts_items") or []
    if not work_items and not part_items:
        return False, "Нельзя завершить: нет работ и запчастей"
    bad_works = [w for w in work_items if int(w.get("price") or 0) <= 0]
    bad_parts = [p for p in part_items if int(p.get("price") or 0) <= 0]
    if bad_works and bad_parts:
        return False, "Нельзя завершить: укажите цены на все работы и запчасти"
    if bad_works:
        return False, "Нельзя завершить: укажите цены на все работы"
    if bad_parts:
        return False, "Нельзя завершить: укажите цены на все запчасти"
    pay = (b.get("payment_form") or "").strip()
    if not pay:
        return False, "Нельзя завершить: укажите форму оплаты (Наличный / По счёту / Безналичный)"
    return True, ""


def complete_booking(bid: int) -> dict:
    try:
        b = bookings_repo.get_booking(bid)
        if not b:
            return {"ok": False, "error": "Не найдена"}
        if b["status"] != "in_progress":
            return {"ok": False, "error": "Запись не в работе"}
        ok, err = _prices_ready_for_completion(bid)
        if not ok:
            return {"ok": False, "error": err}
        bookings_repo.complete_booking(bid)
        try:
            from core.infrastructure.adapters.legacy_sync_hook import hook_booking_completed
            hook_booking_completed(bid, actor_type="web", channel="webapp")
        except Exception:
            pass
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def cancel_booking(bid: int) -> dict:
    try:
        b = bookings_repo.get_booking(bid)
        if not b:
            return {"ok": False, "error": "Не найдена"}
        bookings_repo.set_status(bid, "cancelled")
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def _to_int(v) -> int:
    if v is None:
        return 0
    s = str(v).strip().replace(" ", "")
    if not s:
        return 0
    try:
        return int(float(s))
    except (ValueError, TypeError):
        return 0
