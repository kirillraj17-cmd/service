"""Сервис расчёта цен."""
import logging
from config import NORM_HOUR_PRICE, SERVICE_PRICES
from db import works as works_repo
from db import parts as parts_repo

logger = logging.getLogger(__name__)


def service_price(service_type: str) -> int:
    return SERVICE_PRICES.get(service_type, 0)


def calculate_work_price(norm_hours: float) -> int:
    return int((norm_hours or 0) * NORM_HOUR_PRICE)


def calculate_booking_total(booking_id: int) -> dict:
    works = works_repo.get_booking_works(booking_id)
    parts = parts_repo.get_booking_parts(booking_id)

    works_total = sum(w.get("price") or 0 for w in works)
    parts_total = sum((p.get("price") or 0) * (p.get("qty") or 1) for p in parts)

    return {
        "works_total": works_total,
        "parts_total": parts_total,
        "grand_total": works_total + parts_total,
        "works_count": len(works),
        "parts_count": len(parts),
    }


def add_work_to_booking(booking_id: int, work_code: str) -> dict:
    w = works_repo.get_work(work_code)
    if not w:
        raise ValueError(f"Работа {work_code} не найдена")

    price = calculate_work_price(w["norm_hours"])
    works_repo.add_booking_work(
        booking_id=booking_id, code=work_code, name=w["name"],
        norm_hours=w["norm_hours"], price=price,
    )

    totals = works_repo.recalc_booking_prices(booking_id)
    return {"work": w, "price": price, "works_total": totals[0], "parts_total": totals[1]}


def add_part_to_booking(booking_id: int, article: str, qty: int = 1) -> dict:
    p = parts_repo.get_part(article)
    if not p:
        raise ValueError(f"Запчасть {article} не найдена")

    if p["stock"] < qty:
        raise ValueError(f"Недостаточно на складе: {p['name']} (остаток {p['stock']})")

    c = parts_repo._c()
    try:
        c.execute("BEGIN")
        parts_repo.add_booking_part(
            booking_id=booking_id, article=article, name=p["name"], price=p["price"], qty=qty,
        )
        parts_repo.mark_part_sold(article, qty=qty)
        c.commit()
    except Exception:
        c.rollback()
        raise

    totals = works_repo.recalc_booking_prices(booking_id)
    return {
        "part": p, "qty": qty, "line_total": p["price"] * qty,
        "new_stock": p["stock"] - qty, "works_total": totals[0], "parts_total": totals[1],
    }


def remove_work_from_booking(booking_work_id: int) -> dict:
    bw = works_repo.get_booking_work(booking_work_id)
    if not bw:
        raise ValueError("Работа не найдена")
    booking_id = bw["booking_id"]
    works_repo.delete_booking_work(booking_work_id)
    totals = works_repo.recalc_booking_prices(booking_id)
    return {"booking_id": booking_id, "works_total": totals[0], "parts_total": totals[1]}


def remove_part_from_booking(booking_part_id: int) -> dict:
    bp = parts_repo.get_booking_part(booking_part_id)
    if not bp:
        raise ValueError("Запчасть не найдена")
    booking_id = bp["booking_id"]
    parts_repo.delete_booking_part(booking_part_id)
    totals = works_repo.recalc_booking_prices(booking_id)
    return {"booking_id": booking_id, "works_total": totals[0], "parts_total": totals[1]}

