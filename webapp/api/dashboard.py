"""Данные для дашборда владельца и мастера (drill-down)."""
from datetime import date, timedelta
from typing import Any

from db import bookings as bookings_repo
from db import analytics as analytics_repo
from db import masters as masters_repo
from db.connection import _c
from core.application.queries.core_order_queries import CoreOrderQueries
from core.infrastructure.repositories.sqlite_core_order_read_repository import SqliteCoreOrderReadRepository


def get_period_range(period: str, ref: date | None = None) -> tuple[str, str, str]:
    """Возвращает (date_from_iso, date_to_iso, label_ru) для периода day/month/year."""
    ref = ref or date.today()
    if period == "day":
        d = ref.isoformat()
        return d, d, f"Сегодня ({ref.strftime('%d.%m.%Y')})"
    if period == "year":
        start = date(ref.year, 1, 1)
        return start.isoformat(), ref.isoformat(), f"Год ({ref.year})"
    # month (default)
    start = date(ref.year, ref.month, 1)
    return start.isoformat(), ref.isoformat(), f"Месяц ({ref.strftime('%m.%Y')})"


def get_owner_dashboard_data() -> dict:
    """Расширенные данные для дашборда владельца/менеджера."""
    from config import CURRENCY

    today_dt = date.today()

    # Базовые KPI
    today_bookings = bookings_repo.count_today_bookings()
    pending = bookings_repo.count_pending()
    in_progress = bookings_repo.count_in_progress()
    overdue = bookings_repo.count_overdue()

    # Финансы (legacy)
    rev_today = analytics_repo.stats_revenue_today()
    rev_month = analytics_repo.stats_revenue_month()
    year = today_dt.strftime("%Y")
    rev_year_row = analytics_repo.stats_period(f"{year}-01-01", f"{year}-12-31")

    # Core KPI
    core_queries = CoreOrderQueries(SqliteCoreOrderReadRepository())
    core_status_counts = core_queries.status_counts()

    # Debts
    c = _c()
    debts_row = c.execute("""
        SELECT COUNT(*) AS cnt, COALESCE(SUM(debt_amount), 0) AS sum_debt
        FROM core_orders
        WHERE status IN ('completed', 'in_progress', 'approved')
          AND COALESCE(debt_amount, 0) > 0
    """).fetchone()

    # Masters performance (месяц — для кликабельности)
    masters_perf = analytics_repo.stats_master_performance(days=30)

    # Attention
    attention = {
        "overdue": len(analytics_repo.overdue_incomplete()),
        "no_master": len(analytics_repo.tomorrow_without_master()),
        "no_price": len(analytics_repo.completed_without_price()),
        "debts": int(debts_row["cnt"] or 0),
    }

    # Chart 30 days
    chart_data = _revenue_last_30_days()

    return {
        "currency": CURRENCY,
        "today": today_bookings,
        "pending": pending,
        "in_progress": in_progress,
        "overdue": overdue,
        "rev_today": rev_today["revenue"],
        "rev_today_count": rev_today["count"],
        "rev_month": rev_month["revenue"],
        "rev_month_count": rev_month["count"],
        "rev_year": rev_year_row.get("revenue", 0),
        "rev_year_count": rev_year_row.get("completed", 0),
        "core_active_orders": core_status_counts.get("approved", 0) + core_status_counts.get("in_progress", 0),
        "core_completed_orders": core_status_counts.get("completed", 0),
        "core_cancelled_orders": core_status_counts.get("cancelled", 0),
        "core_total_orders": sum(core_status_counts.values()),
        "debts_count": int(debts_row["cnt"] or 0),
        "debts_sum": debts_row["sum_debt"] or 0,
        "today_bookings": bookings_repo.bookings_on_date(today_dt)[:5],
        "attention": attention,
        "chart": chart_data,
        "masters_performance": masters_perf[:8],
    }


def _revenue_last_30_days() -> list[dict]:
    today = date.today()
    d_from = (today - timedelta(days=29)).isoformat()
    d_to = today.isoformat()

    c = _c()
    rows = c.execute("""
        SELECT booking_date AS d,
               SUM(COALESCE(price_service,0) + COALESCE(price_parts,0)) AS revenue,
               COUNT(*) AS cnt
        FROM bookings
        WHERE status='completed' AND booking_date BETWEEN ? AND ?
        GROUP BY booking_date
        ORDER BY booking_date
    """, (d_from, d_to)).fetchall()

    by_date = {r["d"]: {"revenue": r["revenue"] or 0, "count": r["cnt"]} for r in rows}
    result = []
    for i in range(30):
        d = (today - timedelta(days=29 - i)).isoformat()
        info = by_date.get(d, {"revenue": 0, "count": 0})
        result.append({
            "date": d,
            "short": d[5:],
            "revenue": info["revenue"],
            "count": info["count"],
        })
    return result


def get_revenue_drilldown(period: str = "month") -> dict[str, Any]:
    """Детализация выручки сервиса за период: итоги + по мастерам + их работы."""
    from config import CURRENCY
    d_from, d_to, label = get_period_range(period)
    c = _c()

    totals = c.execute("""
        SELECT
            COUNT(*) AS total_cnt,
            COALESCE(SUM(COALESCE(price_service,0) + COALESCE(price_parts,0)), 0) AS revenue,
            COALESCE(SUM(COALESCE(price_service,0)), 0) AS service_rev,
            COALESCE(SUM(COALESCE(price_parts,0)), 0) AS parts_rev,
            COALESCE(AVG(COALESCE(price_service,0) + COALESCE(price_parts,0)), 0) AS avg_check
        FROM bookings
        WHERE status='completed' AND booking_date BETWEEN ? AND ?
    """, (d_from, d_to)).fetchone()

    master_rows = c.execute("""
        SELECT
            master_id,
            COALESCE(master_name, 'Без мастера') AS master_name,
            COUNT(*) AS cnt,
            COALESCE(SUM(COALESCE(price_service,0) + COALESCE(price_parts,0)), 0) AS revenue,
            COALESCE(SUM(COALESCE(price_service,0)), 0) AS service_rev,
            COALESCE(SUM(COALESCE(price_parts,0)), 0) AS parts_rev
        FROM bookings
        WHERE status='completed' AND booking_date BETWEEN ? AND ?
        GROUP BY master_id, master_name
        ORDER BY revenue DESC
    """, (d_from, d_to)).fetchall()

    masters = []
    for m in master_rows:
        bookings = c.execute("""
            SELECT id, booking_date, booking_time, full_name, phone, service_type,
                   vehicle_type, vehicle_model, work_done, parts_used,
                   COALESCE(price_service,0) AS price_service,
                   COALESCE(price_parts,0) AS price_parts,
                   (COALESCE(price_service,0) + COALESCE(price_parts,0)) AS total,
                   status, completed_at
            FROM bookings
            WHERE status='completed' AND booking_date BETWEEN ? AND ?
              AND (master_id IS ? OR (master_id IS NULL AND ? IS NULL))
              AND COALESCE(master_name, 'Без мастера') = ?
            ORDER BY booking_date DESC, booking_time DESC
        """, (d_from, d_to, m["master_id"], m["master_id"], m["master_name"])).fetchall()
        masters.append({
            "master_id": m["master_id"],
            "master_name": m["master_name"],
            "cnt": m["cnt"],
            "revenue": m["revenue"],
            "service_rev": m["service_rev"],
            "parts_rev": m["parts_rev"],
            "bookings": [dict(b) for b in bookings],
        })

    return {
        "period": period,
        "label": label,
        "date_from": d_from,
        "date_to": d_to,
        "currency": CURRENCY,
        "total_cnt": totals["total_cnt"] or 0,
        "revenue": totals["revenue"] or 0,
        "service_rev": totals["service_rev"] or 0,
        "parts_rev": totals["parts_rev"] or 0,
        "avg_check": round(totals["avg_check"] or 0, 2),
        "masters": masters,
    }


def get_master_period_detail(master_id: int, period: str = "month") -> dict[str, Any]:
    """Детализация работ мастера за период (для мастера и владельца)."""
    from config import CURRENCY
    d_from, d_to, label = get_period_range(period)
    c = _c()

    m = masters_repo.get_master(master_id)
    master_name = m["name"] if m else f"ID {master_id}"

    totals = c.execute("""
        SELECT
            COUNT(*) AS total_cnt,
            SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END) AS completed_cnt,
            SUM(CASE WHEN status IN ('approved','in_progress') THEN 1 ELSE 0 END) AS active_cnt,
            COALESCE(SUM(CASE WHEN status='completed'
                THEN COALESCE(price_service,0) + COALESCE(price_parts,0) ELSE 0 END), 0) AS revenue,
            COALESCE(SUM(CASE WHEN status='completed'
                THEN COALESCE(price_service,0) ELSE 0 END), 0) AS service_rev,
            COALESCE(SUM(CASE WHEN status='completed'
                THEN COALESCE(price_parts,0) ELSE 0 END), 0) AS parts_rev
        FROM bookings
        WHERE master_id = ? AND booking_date BETWEEN ? AND ?
    """, (master_id, d_from, d_to)).fetchone()

    completed = c.execute("""
        SELECT id, booking_date, booking_time, full_name, phone, service_type,
               vehicle_type, vehicle_model, work_done, parts_used,
               COALESCE(price_service,0) AS price_service,
               COALESCE(price_parts,0) AS price_parts,
               (COALESCE(price_service,0) + COALESCE(price_parts,0)) AS total,
               status, completed_at, comment, manager_comment
        FROM bookings
        WHERE master_id = ? AND status='completed' AND booking_date BETWEEN ? AND ?
        ORDER BY booking_date DESC, booking_time DESC
    """, (master_id, d_from, d_to)).fetchall()

    active = c.execute("""
        SELECT id, booking_date, booking_time, full_name, phone, service_type,
               vehicle_type, vehicle_model, work_done, parts_used,
               COALESCE(price_service,0) AS price_service,
               COALESCE(price_parts,0) AS price_parts, status
        FROM bookings
        WHERE master_id = ? AND status IN ('approved','in_progress','confirmed')
          AND booking_date BETWEEN ? AND ?
        ORDER BY booking_date, booking_time
    """, (master_id, d_from, d_to)).fetchall()

    avg_check = 0
    if (totals["completed_cnt"] or 0) > 0:
        avg_check = round((totals["revenue"] or 0) / totals["completed_cnt"], 2)

    # earnings % (как в master_earnings, по периоду)
    percent = 40
    try:
        import os
        percent = int(os.getenv("MASTER_PERCENT", "40"))
    except Exception:
        percent = 40
    earn = int((totals["service_rev"] or 0) * percent / 100)

    return {
        "period": period,
        "label": label,
        "date_from": d_from,
        "date_to": d_to,
        "currency": CURRENCY,
        "master_id": master_id,
        "master_name": master_name,
        "master": dict(m) if m else None,
        "total_cnt": totals["total_cnt"] or 0,
        "completed_cnt": totals["completed_cnt"] or 0,
        "active_cnt": totals["active_cnt"] or 0,
        "revenue": totals["revenue"] or 0,
        "service_rev": totals["service_rev"] or 0,
        "parts_rev": totals["parts_rev"] or 0,
        "avg_check": avg_check,
        "earn_percent": percent,
        "earn_amount": earn,
        "completed": [dict(r) for r in completed],
        "active": [dict(r) for r in active],
    }