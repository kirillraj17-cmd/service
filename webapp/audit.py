"""Логи действий пользователей веб-интерфейса."""
import logging
from datetime import datetime
from db.connection import _c

logger = logging.getLogger(__name__)


def init_audit_table():
    """Создаёт таблицу web_audit_log, если её нет."""
    _c().executescript("""
CREATE TABLE IF NOT EXISTS web_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    username TEXT,
    role TEXT,
    action TEXT NOT NULL,
    target_type TEXT,
    target_id TEXT,
    details TEXT,
    ip TEXT,
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON web_audit_log(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_user ON web_audit_log(user_id);
CREATE INDEX IF NOT EXISTS idx_audit_action ON web_audit_log(action);
""")
    _c().commit()


def log_action(user: dict | None, action: str,
               target_type: str = "", target_id: str = "",
               details: str = "", ip: str = "") -> None:
    """Записывает действие в лог."""
    try:
        if user:
            uid = user.get("id")
            username = user.get("username")
            role = user.get("role")
        else:
            uid = None
            username = "anonymous"
            role = ""

        _c().execute("""
            INSERT INTO web_audit_log
            (user_id, username, role, action, target_type, target_id, details, ip, created_at)
            VALUES (?,?,?,?,?,?,?,?,?)
        """, (uid, username, role, action, target_type, target_id,
              details[:1000], ip, datetime.now().isoformat()))
        _c().commit()
    except Exception as e:
        logger.error(f"[audit] не удалось записать действие: {e}")


def list_actions(username: str = "", action: str = "",
                 date_from: str = "", date_to: str = "",
                 page: int = 1, per_page: int = 100) -> dict:
    """Список логов с фильтрами."""
    sql = "SELECT * FROM web_audit_log WHERE 1=1"
    params = []

    if username:
        sql += " AND username = ?"
        params.append(username)
    if action:
        sql += " AND action = ?"
        params.append(action)
    if date_from:
        sql += " AND created_at >= ?"
        params.append(date_from + "T00:00:00")
    if date_to:
        sql += " AND created_at <= ?"
        params.append(date_to + "T23:59:59")

    count_sql = sql.replace("SELECT *", "SELECT COUNT(*) AS n", 1)
    total = _c().execute(count_sql, params).fetchone()["n"]
    pages = max(1, (total + per_page - 1) // per_page)
    page = max(1, min(page, pages))

    sql += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
    params.extend([per_page, (page - 1) * per_page])

    rows = _c().execute(sql, params).fetchall()
    return {
        "items": [dict(r) for r in rows],
        "total": total, "page": page, "pages": pages,
        "filters": {
            "username": username, "action": action,
            "date_from": date_from, "date_to": date_to,
        },
    }


def list_unique_usernames() -> list[str]:
    rows = _c().execute(
        "SELECT DISTINCT username FROM web_audit_log ORDER BY username"
    ).fetchall()
    return [r["username"] for r in rows if r["username"]]


def list_unique_actions() -> list[str]:
    rows = _c().execute(
        "SELECT DISTINCT action FROM web_audit_log ORDER BY action"
    ).fetchall()
    return [r["action"] for r in rows if r["action"]]