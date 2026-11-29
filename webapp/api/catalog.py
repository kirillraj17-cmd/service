"""API для каталога запчастей и работ."""
from db import parts as parts_repo
from db import works as works_repo
from db.connection import _c


PER_PAGE = 50


# ---------- ЗАПЧАСТИ ----------
def list_parts(search: str = "", model: str = "", sort: str = "name",
               page: int = 1) -> dict:
    """Список запчастей с фильтрами."""
    sql = "SELECT * FROM parts WHERE 1=1"
    params = []

    if search:
        s = f"%{search}%"
        sql += " AND (article LIKE ? OR name LIKE ? OR part_category LIKE ?)"
        params.extend([s, s, s])
    if model:
        sql += " AND category = ?"
        params.append(model)

    if sort == "price_asc":
        sql += " ORDER BY price ASC"
    elif sort == "price_desc":
        sql += " ORDER BY price DESC"
    elif sort == "stock":
        sql += " ORDER BY stock ASC"
    else:
        sql += " ORDER BY name"

    # Total
    count_sql = "SELECT COUNT(*) AS n FROM parts WHERE 1=1"
    count_params = []
    if search:
        s = f"%{search}%"
        count_sql += " AND (article LIKE ? OR name LIKE ? OR part_category LIKE ?)"
        count_params.extend([s, s, s])
    if model:
        count_sql += " AND category = ?"
        count_params.append(model)

    total = _c().execute(count_sql, count_params).fetchone()["n"]
    pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
    page = max(1, min(page, pages))

    sql += " LIMIT ? OFFSET ?"
    params.extend([PER_PAGE, (page - 1) * PER_PAGE])

    rows = _c().execute(sql, params).fetchall()
    return {
        "items": [dict(r) for r in rows],
        "total": total, "page": page, "pages": pages,
        "filters": {"search": search, "model": model, "sort": sort},
    }


def all_part_models() -> list[str]:
    """Список всех моделей (parts.category)."""
    rows = _c().execute(
        "SELECT DISTINCT category FROM parts WHERE category IS NOT NULL ORDER BY category"
    ).fetchall()
    return [r["category"] for r in rows]


def get_part(article: str) -> dict | None:
    return parts_repo.get_part(article)


def update_part(article: str, data: dict) -> dict:
    """Обновляет цену/остаток/название/категорию."""
    try:
        p = parts_repo.get_part(article)
        if not p:
            return {"ok": False, "error": "Запчасть не найдена"}

        name = (data.get("name") or "").strip() or p["name"]
        price = _to_int(data.get("price"))
        stock = _to_int(data.get("stock"))
        category = (data.get("category") or "").strip()
        part_category = (data.get("part_category") or "").strip()

        _c().execute("""
            UPDATE parts SET name=?, price=?, stock=?, category=?, part_category=?
            WHERE article=?
        """, (name, price, stock, category, part_category, article))
        _c().commit()
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def delete_part(article: str) -> dict:
    try:
        parts_repo.delete_part(article)
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ---------- РАБОТЫ ----------
def list_works(search: str = "", model: str = "", sort: str = "name",
               page: int = 1) -> dict:
    sql = "SELECT * FROM works WHERE 1=1"
    params = []

    if search:
        s = f"%{search}%"
        sql += " AND (code LIKE ? OR name LIKE ? OR model LIKE ?)"
        params.extend([s, s, s])
    if model:
        sql += " AND model = ?"
        params.append(model)

    if sort == "norm":
        sql += " ORDER BY norm_hours DESC"
    elif sort == "price":
        sql += " ORDER BY price DESC"
    else:
        sql += " ORDER BY name"

    count_sql = "SELECT COUNT(*) AS n FROM works WHERE 1=1"
    count_params = []
    if search:
        s = f"%{search}%"
        count_sql += " AND (code LIKE ? OR name LIKE ? OR model LIKE ?)"
        count_params.extend([s, s, s])
    if model:
        count_sql += " AND model = ?"
        count_params.append(model)

    total = _c().execute(count_sql, count_params).fetchone()["n"]
    pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
    page = max(1, min(page, pages))

    sql += " LIMIT ? OFFSET ?"
    params.extend([PER_PAGE, (page - 1) * PER_PAGE])

    rows = _c().execute(sql, params).fetchall()
    return {
        "items": [dict(r) for r in rows],
        "total": total, "page": page, "pages": pages,
        "filters": {"search": search, "model": model, "sort": sort},
    }


def all_work_models() -> list[str]:
    rows = _c().execute(
        "SELECT DISTINCT model FROM works WHERE model IS NOT NULL ORDER BY model"
    ).fetchall()
    return [r["model"] for r in rows]


def get_work(code: str) -> dict | None:
    return works_repo.get_work(code)


def update_work(code: str, data: dict) -> dict:
    try:
        w = works_repo.get_work(code)
        if not w:
            return {"ok": False, "error": "Работа не найдена"}

        name = (data.get("name") or "").strip() or w["name"]
        model = (data.get("model") or "").strip() or w["model"]
        norm_hours = _to_float(data.get("norm_hours"))
        price = _to_int(data.get("price"))
        category = (data.get("category") or "").strip()

        _c().execute("""
            UPDATE works SET name=?, norm_hours=?, price=?, category=?, model=?
            WHERE code=?
        """, (name, norm_hours, price, category, model, code))
        _c().commit()
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def delete_work(code: str) -> dict:
    try:
        works_repo.delete_work(code)
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def create_part(data: dict) -> dict:
    try:
        article = (data.get("article") or "").strip()
        name = (data.get("name") or "").strip()
        if not article or not name:
            return {"ok": False, "error": "Артикул и название обязательны"}
        if parts_repo.get_part(article):
            return {"ok": False, "error": "Запчасть с таким артикулом уже существует"}
        price = _to_int(data.get("price"))
        stock = _to_int(data.get("stock"))
        category = (data.get("category") or "").strip() or None
        part_category = (data.get("part_category") or "").strip() or None
        parts_repo.upsert_part(article, name, price=price, cost=0, stock=stock,
                               sold=0, category=category, part_category=part_category)
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def create_work(data: dict) -> dict:
    try:
        name = (data.get("name") or "").strip()
        if not name:
            return {"ok": False, "error": "Название обязательно"}
        model = (data.get("model") or "").strip() or "Общая"
        norm_hours = _to_float(data.get("norm_hours"))
        price = _to_int(data.get("price"))
        category = (data.get("category") or "").strip() or None
        works_repo.upsert_work(model, name, norm_hours=norm_hours, category=category, price=price)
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