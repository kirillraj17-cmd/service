"""API для аналитики (веб)."""
from db import analytics as ar
from db.connection import _c
from db import works as works_repo
from config import CURRENCY
from utils.validators import WEEKDAY_RU


def get_full_analytics() -> dict:
    """Расширенная аналитика владельца."""
    summary = ar.stats_summary()
    revenue_total = ar.stats_revenue_total()
    months = ar.stats_revenue_by_month(12)
    by_service = ar.stats_revenue_by_service()
    top_clients = ar.stats_top_clients(10)
    top_parts = ar.stats_top_parts(15)
    top_works = works_repo.top_works(15)

    visits = ar.stats_client_visits()
    repeat_rate = ar.stats_repeat_rate()
    avg_days = ar.stats_avg_days_between()

    weekdays = ar.stats_by_weekday()
    weekday_list = [{"day": WEEKDAY_RU[i], "count": weekdays.get(i, 0)} for i in range(7)]

    # Masters performance
    masters_perf = ar.stats_master_performance(days=30)

    # Debts (core)
    c = _c()
    debts_row = c.execute("""
        SELECT
            (SELECT COUNT(*) FROM core_orders WHERE COALESCE(debt_amount,0) > 0) AS core_debts_cnt,
            (SELECT COALESCE(SUM(debt_amount),0) FROM core_orders WHERE COALESCE(debt_amount,0) > 0) AS core_debts_sum
    """).fetchone()

    return {
        "currency": CURRENCY,
        "summary": summary,
        "revenue_total": revenue_total,
        "months": months,
        "by_service": by_service,
        "top_clients": top_clients,
        "top_parts": top_parts,
        "top_works": top_works,
        "visits": visits,
        "repeat_rate": repeat_rate,
        "avg_days": avg_days,
        "weekdays": weekday_list,
        "masters_performance": masters_perf,
        "debts": {
            "count": debts_row["core_debts_cnt"] or 0,
            "sum": debts_row["core_debts_sum"] or 0,
        },
    }