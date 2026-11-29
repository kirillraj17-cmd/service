"""Аналитика — SQL-запросы для отчётов."""
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from db.connection import _c


# ---------- Общее ----------
def stats_summary():
    c = _c()
    total = c.execute("SELECT COUNT(*) n FROM bookings").fetchone()["n"]
    completed = c.execute("SELECT COUNT(*) n FROM bookings WHERE status='completed'").fetchone()["n"]
    cancelled = c.execute("SELECT COUNT(*) n FROM bookings WHERE status='cancelled'").fetchone()["n"]
    clients = c.execute("SELECT COUNT(*) n FROM clients").fetchone()["n"]
    avg = c.execute("SELECT AVG(rating) a FROM feedback WHERE rating IS NOT NULL").fetchone()["a"]
    rate = round(cancelled * 100 / total, 1) if total else 0
    return {
        "total": total, "completed": completed, "cancelled": cancelled,
        "clients": clients, "avg_rating": round(avg, 2) if avg else None,
        "cancel_rate": rate,
    }


def stats_by_service():
    rows = _c().execute("""SELECT service_type, COUNT(*) n FROM bookings
                           GROUP BY service_type ORDER BY n DESC""").fetchall()
    return [(r["service_type"], r["n"]) for r in rows]


def stats_by_weekday():
    rows = _c().execute("SELECT booking_date FROM bookings").fetchall()
    out = {}
    for r in rows:
        wd = date.fromisoformat(r["booking_date"]).weekday()
        out[wd] = out.get(wd, 0) + 1
    return out


def stats_by_months(months=6):
    rows = _c().execute("""SELECT strftime('%Y-%m', booking_date) AS ym,
                           COUNT(*) AS total,
                           SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END) AS completed,
                           SUM(CASE WHEN status='cancelled' THEN 1 ELSE 0 END) AS cancelled,
                           SUM(CASE WHEN status='completed'
                               THEN COALESCE(price_service,0) + COALESCE(price_parts,0)
                               ELSE 0 END) AS revenue
                           FROM bookings GROUP BY ym ORDER BY ym DESC LIMIT ?""",
                        (months,)).fetchall()
    return [dict(r) for r in rows]


def stats_top_clients(limit=10):
    rows = _c().execute("""SELECT full_name, phone, COUNT(*) AS cnt,
                           SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END) AS completed,
                           SUM(CASE WHEN status='completed'
                               THEN COALESCE(price_service,0) + COALESCE(price_parts,0)
                               ELSE 0 END) AS revenue
                           FROM bookings GROUP BY phone ORDER BY revenue DESC LIMIT ?""",
                        (limit,)).fetchall()
    return [dict(r) for r in rows]


def stats_revenue_total():
    row = _c().execute("""SELECT
        SUM(COALESCE(price_service,0) + COALESCE(price_parts,0)) AS revenue,
        COUNT(*) AS cnt,
        AVG(COALESCE(price_service,0) + COALESCE(price_parts,0)) AS avg_check
        FROM bookings WHERE status='completed'""").fetchone()
    return {
        "revenue": row["revenue"] or 0,
        "count": row["cnt"] or 0,
        "avg_check": round(row["avg_check"] or 0, 2),
    }


def stats_revenue_by_service():
    rows = _c().execute("""SELECT service_type,
                           COUNT(*) AS cnt,
                           SUM(COALESCE(price_service,0)) AS service_rev,
                           SUM(COALESCE(price_parts,0)) AS parts_rev,
                           SUM(COALESCE(price_service,0) + COALESCE(price_parts,0)) AS total_rev
                           FROM bookings WHERE status='completed'
                           GROUP BY service_type ORDER BY total_rev DESC""").fetchall()
    return [dict(r) for r in rows]


def stats_revenue_by_month(months=6):
    rows = _c().execute("""SELECT strftime('%Y-%m', booking_date) AS ym,
                           SUM(COALESCE(price_service,0)) AS service_rev,
                           SUM(COALESCE(price_parts,0)) AS parts_rev,
                           SUM(COALESCE(price_service,0) + COALESCE(price_parts,0)) AS total_rev,
                           COUNT(*) AS cnt
                           FROM bookings WHERE status='completed'
                           GROUP BY ym ORDER BY ym DESC LIMIT ?""",
                        (months,)).fetchall()
    return [dict(r) for r in rows]


def stats_client_visits():
    rows = _c().execute("""SELECT phone, COUNT(*) AS visits
                           FROM bookings WHERE status='completed'
                           GROUP BY phone""").fetchall()
    once = sum(1 for r in rows if r["visits"] == 1)
    twice = sum(1 for r in rows if r["visits"] == 2)
    three_plus = sum(1 for r in rows if r["visits"] >= 3)
    return {
        "once": once, "twice": twice, "three_plus": three_plus,
        "total_clients": len(rows),
    }


def stats_repeat_rate():
    rows = _c().execute("""SELECT phone, COUNT(*) AS visits
                           FROM bookings WHERE status='completed'
                           GROUP BY phone""").fetchall()
    total = len(rows)
    if total == 0:
        return 0.0
    repeat = sum(1 for r in rows if r["visits"] >= 2)
    return round(repeat * 100 / total, 1)


def stats_avg_days_between():
    rows = _c().execute("""SELECT phone, booking_date
                           FROM bookings WHERE status='completed'
                           ORDER BY phone, booking_date""").fetchall()
    by_phone = defaultdict(list)
    for r in rows:
        by_phone[r["phone"]].append(date.fromisoformat(r["booking_date"]))
    intervals = []
    for phone, dates in by_phone.items():
        if len(dates) < 2:
            continue
        for i in range(1, len(dates)):
            intervals.append((dates[i] - dates[i - 1]).days)
    if not intervals:
        return 0.0
    return round(sum(intervals) / len(intervals), 1)


def stats_top_parts(limit=10):
    rows = _c().execute("""SELECT parts_used FROM bookings
                           WHERE status='completed' AND parts_used IS NOT NULL
                           AND parts_used != '-' AND parts_used != ''""").fetchall()
    counter = Counter()
    for r in rows:
        parts = re.split(r"[;,]", r["parts_used"])
        for p in parts:
            p = p.strip()
            if p:
                counter[p] += 1
    return counter.most_common(limit)


# ---------- Выручка за сегодня/месяц ----------
def stats_revenue_today():
    today = date.today().isoformat()
    row = _c().execute("""
        SELECT SUM(COALESCE(price_service,0) + COALESCE(price_parts,0)) AS revenue,
               COUNT(*) AS cnt
        FROM bookings WHERE status='completed' AND booking_date=?
    """, (today,)).fetchone()
    return {"revenue": row["revenue"] or 0, "count": row["cnt"] or 0}


def stats_revenue_month():
    ym = date.today().strftime("%Y-%m")
    row = _c().execute("""
        SELECT SUM(COALESCE(price_service,0) + COALESCE(price_parts,0)) AS revenue,
               COUNT(*) AS cnt
        FROM bookings WHERE status='completed'
        AND strftime('%Y-%m', booking_date)=?
    """, (ym,)).fetchone()
    return {"revenue": row["revenue"] or 0, "count": row["cnt"] or 0}


# ---------- За период ----------
def stats_period(date_from: str, date_to: str):
    row = _c().execute("""
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END) AS completed,
            SUM(CASE WHEN status='cancelled' THEN 1 ELSE 0 END) AS cancelled,
            SUM(CASE WHEN status='completed'
                THEN COALESCE(price_service,0) + COALESCE(price_parts,0)
                ELSE 0 END) AS revenue,
            AVG(CASE WHEN status='completed'
                THEN COALESCE(price_service,0) + COALESCE(price_parts,0)
                END) AS avg_check
        FROM bookings WHERE booking_date BETWEEN ? AND ?
    """, (date_from, date_to)).fetchone()
    return {
        "total": row["total"] or 0,
        "completed": row["completed"] or 0,
        "cancelled": row["cancelled"] or 0,
        "revenue": row["revenue"] or 0,
        "avg_check": round(row["avg_check"] or 0, 2),
    }


def stats_period_by_service(date_from: str, date_to: str):
    rows = _c().execute("""
        SELECT service_type, COUNT(*) AS cnt,
               SUM(COALESCE(price_service,0) + COALESCE(price_parts,0)) AS revenue
        FROM bookings
        WHERE status='completed' AND booking_date BETWEEN ? AND ?
        GROUP BY service_type ORDER BY revenue DESC
    """, (date_from, date_to)).fetchall()
    return [dict(r) for r in rows]


def stats_period_by_master(date_from: str, date_to: str):
    rows = _c().execute("""
        SELECT master_name, COUNT(*) AS cnt,
               SUM(COALESCE(price_service,0) + COALESCE(price_parts,0)) AS revenue
        FROM bookings
        WHERE status='completed' AND booking_date BETWEEN ? AND ?
        AND master_name IS NOT NULL AND master_name != ''
        GROUP BY master_name ORDER BY revenue DESC
    """, (date_from, date_to)).fetchall()
    return [dict(r) for r in rows]


# ---------- Требуют внимания ----------
def overdue_incomplete():
    today = date.today().isoformat()
    rows = _c().execute("""
        SELECT * FROM bookings
        WHERE status IN ('confirmed','approved','in_progress')
        AND booking_date < ?
        ORDER BY booking_date DESC LIMIT 20
    """, (today,)).fetchall()
    return [dict(r) for r in rows]


def tomorrow_without_master():
    tmrw = (date.today() + timedelta(days=1)).isoformat()
    rows = _c().execute("""
        SELECT * FROM bookings
        WHERE booking_date = ?
        AND status IN ('confirmed','approved')
        AND (master_id IS NULL OR master_id = 0)
        ORDER BY booking_time
    """, (tmrw,)).fetchall()
    return [dict(r) for r in rows]


def completed_without_price():
    rows = _c().execute("""
        SELECT * FROM bookings
        WHERE status='completed'
        AND (COALESCE(price_service,0) + COALESCE(price_parts,0)) = 0
        ORDER BY completed_at DESC LIMIT 20
    """).fetchall()
    return [dict(r) for r in rows]


# ---------- Новые KPI для владельца ----------
def stats_coupons_and_debts():
    """Долги (неоплаченные завершённые) и доп. метрики."""
    c = _c()
    # Завершённые без оплаты
    unpaid_row = c.execute("""
        SELECT
            COUNT(*) AS cnt,
            COALESCE(SUM(COALESCE(price_service,0) + COALESCE(price_parts,0)), 0) AS sum_unpaid
        FROM bookings
        WHERE status = 'completed'
          AND COALESCE(price_service,0) + COALESCE(price_parts,0) > 0
          AND id NOT IN (
              SELECT booking_id FROM booking_parts WHERE 1=0
          )
    """).fetchone()
    # Просто записи в статусе completed с price > 0
    total_done = c.execute("""
        SELECT COUNT(*) AS cnt,
               COALESCE(SUM(COALESCE(price_service,0) + COALESCE(price_parts,0)), 0) AS total_sum
        FROM bookings
        WHERE status='completed'
    """).fetchone()
    return {
        "completed_paid_cnt": total_done["cnt"],
        "completed_total_sum": total_done["total_sum"],
    }


def stats_master_performance(days: int = 30) -> list[dict]:
    """Статистика по мастерам за период: записи, выручка, средний чек, простой."""
    from db.masters import list_masters
    d_from = (date.today() - timedelta(days=days - 1)).isoformat()
    d_to = date.today().isoformat()
    result = []
    masters = list_masters(active_only=False)
    c = _c()
    for m in masters:
        mid = m["user_id"]
        row = c.execute("""
            SELECT
                COUNT(*) AS total_cnt,
                SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END) AS completed_cnt,
                SUM(CASE WHEN status='cancelled' THEN 1 ELSE 0 END) AS cancelled_cnt,
                COALESCE(SUM(CASE WHEN status='completed'
                    THEN COALESCE(price_service,0) + COALESCE(price_parts,0)
                    ELSE 0 END), 0) AS revenue
            FROM bookings
            WHERE master_id = ?
              AND booking_date BETWEEN ? AND ?
        """, (mid, d_from, d_to)).fetchone()

        total_cnt = row["total_cnt"] or 0
        completed_cnt = row["completed_cnt"] or 0
        cancelled_cnt = row["cancelled_cnt"] or 0
        revenue = row["revenue"] or 0
        avg_check = round(revenue / completed_cnt, 2) if completed_cnt else 0
        util = round(completed_cnt / total_cnt * 100, 1) if total_cnt else 0.0

        result.append({
            "user_id": mid,
            "name": m.get("name") or f"ID {mid}",
            "is_active": m.get("is_active", 1),
            "total_cnt": total_cnt,
            "completed_cnt": completed_cnt,
            "cancelled_cnt": cancelled_cnt,
            "revenue": revenue,
            "avg_check": avg_check,
            "utilization": util,
        })
    result.sort(key=lambda x: x["revenue"], reverse=True)
    return result


def masters_idle(days=7):
    from db.masters import list_masters
    dt = (date.today() - timedelta(days=days)).isoformat()
    result = []
    for m in list_masters(active_only=True):
        cnt = _c().execute("""
            SELECT COUNT(*) AS n FROM bookings
            WHERE master_id = ? AND booking_date >= ?
        """, (m["user_id"], dt)).fetchone()["n"]
        if cnt == 0:
            result.append(m)
    return result


# ---------- Заработок мастера ----------
def master_earnings(master_user_id: int, percent: int = 40) -> dict:
    """Заработок мастера = процент от суммы price_service его завершённых записей.

    Запчасти НЕ учитываются — мастер получает только с работ.
    """
    today = date.today().isoformat()
    ym = date.today().strftime("%Y-%m")
    y = date.today().strftime("%Y")

    c = _c()

    def _sum(sql, params):
        row = c.execute(sql, params).fetchone()
        return (row["s"] or 0, row["n"] or 0) if row else (0, 0)

    total_s, total_n = _sum("""
        SELECT SUM(COALESCE(price_service,0)) AS s, COUNT(*) AS n
        FROM bookings
        WHERE master_id=? AND status='completed'
    """, (master_user_id,))

    today_s, today_n = _sum("""
        SELECT SUM(COALESCE(price_service,0)) AS s, COUNT(*) AS n
        FROM bookings
        WHERE master_id=? AND status='completed' AND booking_date=?
    """, (master_user_id, today))

    month_s, month_n = _sum("""
        SELECT SUM(COALESCE(price_service,0)) AS s, COUNT(*) AS n
        FROM bookings
        WHERE master_id=? AND status='completed'
        AND strftime('%Y-%m', booking_date)=?
    """, (master_user_id, ym))

    year_s, year_n = _sum("""
        SELECT SUM(COALESCE(price_service,0)) AS s, COUNT(*) AS n
        FROM bookings
        WHERE master_id=? AND status='completed'
        AND strftime('%Y', booking_date)=?
    """, (master_user_id, y))

    p = percent / 100.0

    return {
        "total_works": total_s,
        "today_works": today_s,
        "month_works": month_s,
        "year_works": year_s,
        "total_earn": int(total_s * p),
        "today_earn": int(today_s * p),
        "month_earn": int(month_s * p),
        "year_earn": int(year_s * p),
        "total_completed": total_n,
        "today_completed": today_n,
        "month_completed": month_n,
        "year_completed": year_n,
        "percent": percent,
    }