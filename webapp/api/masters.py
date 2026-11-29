"""API для мастеров."""
import os
from db import masters as masters_repo
from db.analytics import master_earnings
from db.connection import _c


def _get_percent() -> int:
    try:
        return int(os.getenv("MASTER_PERCENT", "40"))
    except ValueError:
        return 40


def list_masters_with_stats() -> list[dict]:
    """Список мастеров + краткая статистика заработка."""
    percent = _get_percent()
    result = []
    for m in masters_repo.list_masters(active_only=False):
        e = master_earnings(m["user_id"], percent=percent)
        result.append({
            **m,
            "earn_today": e["today_earn"],
            "earn_month": e["month_earn"],
            "earn_total": e["total_earn"],
            "completed": e["total_completed"],
            "percent": percent,
        })
    return result


def get_master_detail(master_id: int) -> dict | None:
    """Полная карточка мастера."""
    m = masters_repo.get_master(master_id)
    if not m:
        return None
    percent = _get_percent()
    e = master_earnings(master_id, percent=percent)
    stats = masters_repo.master_stats(master_id)
    return {
        "master": m,
        "earnings": e,
        "stats": stats,
        "percent": percent,
    }


def update_master(master_id: int, name: str, phone: str, is_active: bool) -> dict:
    """Обновление данных мастера."""
    try:
        name = (name or "").strip()
        phone = (phone or "").strip()
        if not name:
            return {"ok": False, "error": "Имя не может быть пустым"}
        _c().execute(
            "UPDATE masters SET name=?, phone=?, is_active=? WHERE user_id=?",
            (name, phone, 1 if is_active else 0, master_id),
        )
        _c().commit()
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def add_master(user_id: int, name: str, phone: str = "") -> dict:
    """Добавляет мастера."""
    try:
        if not name.strip():
            return {"ok": False, "error": "Имя не может быть пустым"}
        masters_repo.add_master(user_id, name.strip(), phone.strip())
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def deactivate_master(master_id: int) -> dict:
    try:
        masters_repo.remove_master(master_id)
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def activate_master(master_id: int) -> dict:
    try:
        masters_repo.activate_master(master_id)
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def delete_master(master_id: int) -> dict:
    """Полное удаление мастера."""
    try:
        _c().execute("DELETE FROM masters WHERE user_id=?", (master_id,))
        _c().commit()
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}