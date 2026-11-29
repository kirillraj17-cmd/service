"""Работа с записями."""
from datetime import date, datetime, time, timedelta
from db.connection import _c


def create_booking(user_id, phone, full_name, vehicle_type, service_type,
                   d: date, t: time, duration_min, comment, vehicle_model=None,
                   vin=None, engine_no=None, payment_form=None, vehicle_year=None, is_warranty=0):
    c = _c()
    # --- автоподстановка VIN/двигателя из data/cfmoto_buyers.xlsx по ФИО ---
    if not vin or not engine_no:
        try:
            from webapp import cfmoto_data
            b_ctx = {
                "full_name": full_name, "phone": phone,
                "vehicle_type": vehicle_type, "vehicle_model": vehicle_model,
                "vin": vin, "engine_no": engine_no,
            }
            info = cfmoto_data.find_for_booking(b_ctx)
            if info:
                if not vin and info.get("vin"):
                    vin = info.get("vin")
                if not engine_no and info.get("engine_no"):
                    engine_no = info.get("engine_no")
        except Exception:
            pass
    cur = c.execute("""INSERT INTO bookings
        (user_id, phone, full_name, vehicle_type, vehicle_model, vehicle_year, vin, engine_no, payment_form,
         service_type, booking_date, booking_time, duration_min, comment, status, is_warranty, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (user_id if user_id is not None else 0, phone, full_name,
                     vehicle_type, vehicle_model, vehicle_year, vin, engine_no, payment_form,
                     service_type,
                     d.isoformat(), t.strftime("%H:%M"), duration_min,
                     comment or "-", "confirmed", int(is_warranty or 0), datetime.now().isoformat()))
    c.commit()
    return cur.lastrowid


def create_offline_booking(phone, full_name, vehicle_type, service_type,
                           d: date, t: time, duration_min, comment,
                           vehicle_model=None,
                           manager_comment=None, master_id=None, master_name=None,
                           vin=None, engine_no=None, payment_form=None, vehicle_year=None, is_warranty=0):
    c = _c()
    # --- автоподстановка VIN/двигателя из data/cfmoto_buyers.xlsx по ФИО ---
    if not vin or not engine_no:
        try:
            from webapp import cfmoto_data
            b_ctx = {
                "full_name": full_name, "phone": phone,
                "vehicle_type": vehicle_type, "vehicle_model": vehicle_model,
                "vin": vin, "engine_no": engine_no,
            }
            info = cfmoto_data.find_for_booking(b_ctx)
            if info:
                if not vin and info.get("vin"):
                    vin = info.get("vin")
                if not engine_no and info.get("engine_no"):
                    engine_no = info.get("engine_no")
        except Exception:
            pass
    cur = c.execute("""INSERT INTO bookings
        (user_id, phone, full_name, vehicle_type, vehicle_model, vehicle_year, vin, engine_no, payment_form,
         service_type, booking_date, booking_time, duration_min, comment, status,
         manager_comment, master_id, master_name, is_warranty, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (0, phone, full_name, vehicle_type, vehicle_model, vehicle_year, vin, engine_no, payment_form,
                     service_type, d.isoformat(), t.strftime("%H:%M"),
                     duration_min, comment or "-", "approved",
                     manager_comment, master_id, master_name, int(is_warranty or 0),
                     datetime.now().isoformat()))
    c.commit()
    return cur.lastrowid


def get_booking(bid):
    row = _c().execute("SELECT * FROM bookings WHERE id=?", (bid,)).fetchone()
    return dict(row) if row else None


def set_status(bid, status):
    _c().execute("UPDATE bookings SET status=? WHERE id=?", (status, bid))
    _c().commit()


def complete_booking(bid):
    now = datetime.now()
    today = now.strftime("%d.%m.%Y")
    _c().execute("""UPDATE bookings
                    SET status='completed', completed_at=?,
                        work_order_open_date=COALESCE(NULLIF(work_order_open_date,''), ?),
                        work_order_close_date=?
                    WHERE id=?""",
                 (now.isoformat(), today, today, bid))
    _c().commit()


def set_comment(bid, comment):
    _c().execute("UPDATE bookings SET comment=? WHERE id=?", (comment, bid))
    _c().commit()


def set_manager_comment(bid, comment):
    _c().execute("UPDATE bookings SET manager_comment=? WHERE id=?", (comment, bid))
    _c().commit()


def set_master(bid, master_id, master_name):
    _c().execute("UPDATE bookings SET master_id=?, master_name=? WHERE id=?",
                 (master_id, master_name, bid))
    _c().commit()


def set_work(bid, mileage, work_done, parts_used):
    _c().execute("UPDATE bookings SET mileage=?, work_done=?, parts_used=? WHERE id=?",
                 (mileage, work_done, parts_used, bid))
    _c().commit()


def set_prices(bid, price_service, price_parts):
    _c().execute("UPDATE bookings SET price_service=?, price_parts=? WHERE id=?",
                 (price_service, price_parts, bid))
    _c().commit()


def reschedule(bid, new_date, new_time):
    _c().execute("UPDATE bookings SET booking_date=?, booking_time=? WHERE id=?",
                 (new_date.isoformat(), new_time.strftime("%H:%M"), bid))
    _c().commit()


def busy_intervals(day: date):
    out = []
    rows = _c().execute("""SELECT booking_time, duration_min FROM bookings
                           WHERE booking_date=? AND status IN ('confirmed','approved','in_progress')""",
                        (day.isoformat(),)).fetchall()
    for r in rows:
        h, m = r["booking_time"].split(":")
        out.append((time(int(h), int(m)), r["duration_min"] or 60))
    blocks = _c().execute("""SELECT block_time, duration_min FROM service_blocks
                             WHERE block_date=?""", (day.isoformat(),)).fetchall()
    for r in blocks:
        h, m = r["block_time"].split(":")
        out.append((time(int(h), int(m)), r["duration_min"] or 60))
    return out


def slot_conflicts(d: date, t: time, duration_min, exclude_id=None) -> bool:
    from config import SERVICE_POSTS
    start = datetime.combine(d, t)
    end = start + timedelta(minutes=duration_min)
    rows = _c().execute("""SELECT id, booking_time, duration_min FROM bookings
                           WHERE booking_date=? AND status IN ('confirmed','approved','in_progress')""",
                        (d.isoformat(),)).fetchall()
    conflicts = 0
    for r in rows:
        if exclude_id and r["id"] == exclude_id:
            continue
        h, m = r["booking_time"].split(":")
        bs = datetime.combine(d, time(int(h), int(m)))
        be = bs + timedelta(minutes=r["duration_min"] or 60)
        if start < be and bs < end:
            conflicts += 1
    blocks = _c().execute("""SELECT block_time, duration_min FROM service_blocks
                             WHERE block_date=?""", (d.isoformat(),)).fetchall()
    for r in blocks:
        h, m = r["block_time"].split(":")
        bs = datetime.combine(d, time(int(h), int(m)))
        be = bs + timedelta(minutes=r["duration_min"] or 60)
        if start < be and bs < end:
            conflicts += 1
    return conflicts >= SERVICE_POSTS


def active_client_bookings(phone):
    rows = _c().execute("""SELECT * FROM bookings WHERE phone=?
                           AND status IN ('confirmed','approved','in_progress')
                           ORDER BY booking_date, booking_time""", (phone,)).fetchall()
    return [dict(r) for r in rows]


def completed_client_bookings(phone):
    rows = _c().execute("""SELECT * FROM bookings WHERE phone=? AND status='completed'
                           ORDER BY booking_date DESC""", (phone,)).fetchall()
    return [dict(r) for r in rows]


def client_bookings(phone):
    rows = _c().execute("SELECT * FROM bookings WHERE phone=? ORDER BY booking_date DESC",
                        (phone,)).fetchall()
    return [dict(r) for r in rows]


def upcoming_active():
    today = date.today().isoformat()
    rows = _c().execute("""SELECT * FROM bookings WHERE booking_date>=?
                           AND status IN ('confirmed','approved','in_progress')
                           ORDER BY booking_date, booking_time""", (today,)).fetchall()
    return [dict(r) for r in rows]


def active_dates():
    rows = _c().execute("""SELECT DISTINCT booking_date FROM bookings
                           WHERE status IN ('confirmed','approved','in_progress')
                           ORDER BY booking_date""").fetchall()
    return [date.fromisoformat(r["booking_date"]) for r in rows]


def bookings_on_date(d: date):
    rows = _c().execute("""SELECT * FROM bookings WHERE booking_date=?
                           AND status IN ('confirmed','approved','in_progress')
                           ORDER BY booking_time""", (d.isoformat(),)).fetchall()
    return [dict(r) for r in rows]


def all_bookings_on_date(d: date):
    rows = _c().execute("""SELECT * FROM bookings WHERE booking_date=?
                           ORDER BY booking_time""", (d.isoformat(),)).fetchall()
    return [dict(r) for r in rows]


def count_today_bookings():
    today = date.today().isoformat()
    row = _c().execute("""SELECT COUNT(*) n FROM bookings
                          WHERE booking_date=? AND status IN ('confirmed','approved','in_progress')""",
                       (today,)).fetchone()
    return row["n"] if row else 0


def count_pending():
    row = _c().execute("SELECT COUNT(*) n FROM bookings WHERE status='confirmed'").fetchone()
    return row["n"] if row else 0


def count_in_progress():
    row = _c().execute("SELECT COUNT(*) n FROM bookings WHERE status='in_progress'").fetchone()
    return row["n"] if row else 0


def count_overdue():
    now = datetime.now()
    today = now.date().isoformat()
    current_time = now.strftime("%H:%M")
    rows = _c().execute("""SELECT id FROM bookings
                           WHERE status IN ('confirmed','approved','in_progress')
                           AND (booking_date < ? OR (booking_date = ? AND booking_time < ?))""",
                        (today, today, current_time)).fetchall()
    return len(rows)


def bookings_pending(limit=20):
    rows = _c().execute("""SELECT * FROM bookings WHERE status='confirmed'
                           ORDER BY booking_date, booking_time LIMIT ?""", (limit,)).fetchall()
    return [dict(r) for r in rows]


def bookings_in_progress(limit=20):
    rows = _c().execute("""SELECT * FROM bookings WHERE status='in_progress'
                           ORDER BY booking_date, booking_time LIMIT ?""", (limit,)).fetchall()
    return [dict(r) for r in rows]


def bookings_overdue(limit=20):
    now = datetime.now()
    today = now.date().isoformat()
    current_time = now.strftime("%H:%M")
    rows = _c().execute("""SELECT * FROM bookings
                           WHERE status IN ('confirmed','approved','in_progress')
                           AND (booking_date < ? OR (booking_date = ? AND booking_time < ?))
                           ORDER BY booking_date, booking_time LIMIT ?""",
                        (today, today, current_time, limit)).fetchall()
    return [dict(r) for r in rows]


# ---------- Функции для мастера ----------
def master_today_bookings(user_id):
    today = date.today().isoformat()
    rows = _c().execute("""SELECT * FROM bookings 
                           WHERE master_id=? AND booking_date=?
                           AND status IN ('approved','in_progress')
                           ORDER BY booking_time""",
                        (user_id, today)).fetchall()
    return [dict(r) for r in rows]


def master_active_bookings(user_id):
    rows = _c().execute("""SELECT * FROM bookings 
                           WHERE master_id=? 
                           AND status IN ('approved','in_progress')
                           ORDER BY booking_date, booking_time""",
                        (user_id,)).fetchall()
    return [dict(r) for r in rows]


def master_completed_bookings(user_id, limit=20):
    rows = _c().execute("""SELECT * FROM bookings 
                           WHERE master_id=? AND status='completed'
                           ORDER BY completed_at DESC LIMIT ?""",
                        (user_id, limit)).fetchall()
    return [dict(r) for r in rows]


def count_master_today(user_id):
    today = date.today().isoformat()
    row = _c().execute("""SELECT COUNT(*) n FROM bookings 
                          WHERE master_id=? AND booking_date=?
                          AND status IN ('approved','in_progress')""",
                       (user_id, today)).fetchone()
    return row["n"] if row else 0


def can_master_access_booking(user_id, booking_id):
    b = get_booking(booking_id)
    if not b:
        return False
    return b.get("master_id") == user_id


def archive_old(days: int = 365) -> int:
    """Архивирует записи старше указанного количества дней."""
    from datetime import date, timedelta
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    c = _c()
    cur = c.execute("""UPDATE bookings SET status='archived'
                       WHERE status IN ('confirmed','approved','in_progress','completed')
                         AND booking_date < ?""", (cutoff,))
    c.commit()
    return cur.rowcount

# ---------- Работы/запчасти по строкам (для web редактирования цен) ----------

def get_booking_works(bid: int):
    rows = _c().execute("SELECT * FROM booking_works WHERE booking_id=? ORDER BY id", (bid,)).fetchall()
    return [dict(r) for r in rows]


def get_booking_parts(bid: int):
    rows = _c().execute("SELECT * FROM booking_parts WHERE booking_id=? ORDER BY id", (bid,)).fetchall()
    return [dict(r) for r in rows]


def replace_booking_works(bid: int, items):
    c = _c()
    c.execute("DELETE FROM booking_works WHERE booking_id=?", (bid,))
    now = datetime.now().isoformat()
    for it in items or []:
        name = (it.get("name") or "").strip()
        if not name:
            continue
        code = (it.get("code") or name[:50]).strip() or name[:50]
        price = int(it.get("price") or 0)
        hour_rate = int(it.get("hour_rate") or 0)
        c.execute(
            "INSERT INTO booking_works (booking_id, code, name, hour_rate, price, created_at) VALUES (?,?,?,?,?,?)",
            (bid, code, name, hour_rate, price, now),
        )
    c.commit()


def replace_booking_parts(bid: int, items):
    c = _c()
    c.execute("DELETE FROM booking_parts WHERE booking_id=?", (bid,))
    now = datetime.now().isoformat()
    for it in items or []:
        article = (it.get("article") or "").strip()
        if not article:
            continue
        name = (it.get("name") or "").strip()
        price = int(it.get("price") or 0)
        qty = int(it.get("qty") or 1)
        if qty <= 0:
            qty = 1
        c.execute(
            "INSERT INTO booking_parts (booking_id, article, name, price, qty, created_at) VALUES (?,?,?,?,?,?)",
            (bid, article, name, price, qty, now),
        )
    c.commit()
