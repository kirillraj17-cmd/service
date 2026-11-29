"""API для клиентов."""
from db import clients as clients_repo
from db import bookings as bookings_repo
from db.connection import _c
from webapp.api import bookings as bookings_api


PER_PAGE = 50


def list_clients(search: str = "", sort: str = "name", page: int = 1) -> dict:
    """Список клиентов с количеством записей и выручкой."""
    sql = """
        SELECT c.*,
               (SELECT COUNT(*) FROM bookings WHERE phone = c.phone) AS bookings_count,
               (SELECT COALESCE(SUM(COALESCE(price_service,0) + COALESCE(price_parts,0)), 0)
                FROM bookings WHERE phone = c.phone AND status='completed') AS revenue
        FROM clients c
        WHERE 1=1
    """
    params = []
    if search:
        s = f"%{search}%"
        sql += " AND (c.full_name LIKE ? OR c.phone LIKE ?)"
        params.extend([s, s])

    if sort == "revenue":
        sql += " ORDER BY revenue DESC"
    elif sort == "bookings":
        sql += " ORDER BY bookings_count DESC"
    elif sort == "date":
        sql += " ORDER BY c.created_at DESC"
    else:
        sql += " ORDER BY c.full_name"

    count_sql = "SELECT COUNT(*) AS n FROM clients WHERE 1=1"
    count_params = []
    if search:
        s = f"%{search}%"
        count_sql += " AND (full_name LIKE ? OR phone LIKE ?)"
        count_params.extend([s, s])

    total = _c().execute(count_sql, count_params).fetchone()["n"]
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
        "filters": {"search": search, "sort": sort},
    }


def _enrich_booking(b: dict) -> dict:
    """Добавляет построчные работы/запчасти и суммы для отображения в истории клиента."""
    bid = b.get("id")
    if not bid:
        b["work_items"] = []
        b["part_line_items"] = []
        b["total_sum"] = (b.get("price_service") or 0) + (b.get("price_parts") or 0)
        return b
    full = bookings_api.get_booking_full(int(bid)) or b
    # keep original fields but prefer enriched
    b = dict(b)
    b["work_items"] = full.get("work_items") or []
    b["part_line_items"] = full.get("part_line_items") or full.get("parts_items") or []
    b["price_service"] = int(full.get("price_service") or b.get("price_service") or 0)
    b["price_parts"] = int(full.get("price_parts") or b.get("price_parts") or 0)
    b["total_sum"] = b["price_service"] + b["price_parts"]
    return b


def get_client_detail(phone: str) -> dict | None:
    """Возвращает полную карточку клиента с историей (работы, запчасти, суммы по каждой записи)."""
    c = clients_repo.get_client(phone)
    if not c:
        return None
    bookings = bookings_repo.client_bookings(phone)
    enriched = [_enrich_booking(dict(b)) for b in bookings]
    total_revenue = sum(
        (b.get("price_service") or 0) + (b.get("price_parts") or 0)
        for b in enriched if b.get("status") == "completed"
    )
    completed = sum(1 for b in enriched if b.get("status") == "completed")
    return {
        "client": c,
        "bookings": enriched,
        "total_revenue": total_revenue,
        "bookings_count": len(enriched),
        "completed_count": completed,
    }


def update_client(phone: str, data: dict) -> dict:
    """Обновляет данные клиента."""
    try:
        c = clients_repo.get_client(phone)
        if not c:
            return {"ok": False, "error": "Клиент не найден"}

        new_phone = (data.get("phone") or "").strip() or phone
        full_name = (data.get("full_name") or "").strip() or c["full_name"]
        vehicle_type = (data.get("vehicle_type") or "").strip()
        preferred_vehicle = (data.get("preferred_vehicle") or "").strip()

        if new_phone != phone:
            _c().execute("UPDATE bookings SET phone=? WHERE phone=?", (new_phone, phone))

        clients_repo.update_client(
            new_phone,
            full_name=full_name,
            vehicle_type=vehicle_type,
            preferred_vehicle=preferred_vehicle,
        )

        if new_phone != phone:
            _c().execute("UPDATE OR REPLACE clients SET phone=? WHERE phone=?",
                         (new_phone, phone))
            _c().commit()

        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def delete_client(phone: str) -> dict:
    try:
        clients_repo.delete_client(phone)
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def delete_client_bookings(phone: str) -> dict:
    try:
        clients_repo.delete_client_bookings(phone)
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}
