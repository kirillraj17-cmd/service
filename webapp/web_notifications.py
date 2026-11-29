"""In-web notifications store + helpers (SQLite-backed, polled by UI)."""
from __future__ import annotations
import json
import logging
from datetime import datetime
from db.connection import _c

logger = logging.getLogger(__name__)


def init_web_notifications_table():
    _c().executescript("""
CREATE TABLE IF NOT EXISTS web_notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_role TEXT,
    target_web_user_id INTEGER,
    target_master_id INTEGER,
    type TEXT,
    title TEXT,
    body TEXT,
    booking_id INTEGER,
    payload TEXT,
    is_read INTEGER DEFAULT 0,
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_web_notif_target ON web_notifications(target_role, target_web_user_id, target_master_id, is_read);
CREATE INDEX IF NOT EXISTS idx_web_notif_created ON web_notifications(created_at DESC);
""")
    _c().commit()


def _insert(target_role=None, target_web_user_id=None, target_master_id=None,
            ntype="info", title="", body="", booking_id=None, payload=None):
    try:
        init_web_notifications_table()
        _c().execute(
            """INSERT INTO web_notifications
               (target_role,target_web_user_id,target_master_id,type,title,body,booking_id,payload,is_read,created_at)
               VALUES (?,?,?,?,?,?,?,?,0,?)""",
            (target_role, target_web_user_id, target_master_id, ntype,
             title or "", body or "", booking_id,
             json.dumps(payload, ensure_ascii=False) if payload is not None else None,
             datetime.now().isoformat()),
        )
        _c().commit()
    except Exception as e:
        logger.error(f"[web_notifications] insert failed: {e}")


def emit_for_staff(ntype: str, title: str, body: str,
                   booking_id: int | None = None, payload=None):
    for role in ("owner", "manager"):
        _insert(target_role=role, ntype=ntype, title=title, body=body,
                booking_id=booking_id, payload=payload)


def emit_for_owner(ntype: str, title: str, body: str,
                   booking_id: int | None = None, payload=None):
    _insert(target_role="owner", ntype=ntype, title=title, body=body,
            booking_id=booking_id, payload=payload)


def emit_for_role(role: str, ntype: str, title: str, body: str,
                  booking_id: int | None = None, payload=None):
    if not role:
        return
    _insert(target_role=role, ntype=ntype, title=title, body=body,
            booking_id=booking_id, payload=payload)


def emit_for_master(master_user_id: int | None, ntype: str, title: str, body: str,
                    booking_id: int | None = None, payload=None):
    if not master_user_id:
        return
    _insert(target_role="master", target_master_id=int(master_user_id),
            ntype=ntype, title=title, body=body, booking_id=booking_id, payload=payload)


def emit_for_web_user(web_user_id: int | None, ntype: str, title: str, body: str,
                      booking_id: int | None = None, payload=None):
    if not web_user_id:
        return
    _insert(target_web_user_id=int(web_user_id), ntype=ntype, title=title, body=body,
            booking_id=booking_id, payload=payload)


def fetch_for_user(user: dict, since_id: int = 0, limit: int = 50) -> list[dict]:
    init_web_notifications_table()
    uid = user.get("id")
    role = user.get("role")
    linked = user.get("linked_user_id")
    params = [since_id]
    conds = ["target_web_user_id = ?"]
    params.append(uid)
    if role:
        conds.append("target_role = ?")
        params.append(role)
    if linked:
        conds.append("(target_role = 'master' AND target_master_id = ?)")
        params.append(int(linked))
    sql = f"""SELECT id,type,title,body,booking_id,created_at
              FROM web_notifications
              WHERE id > ? AND ({" OR ".join(conds)})
              ORDER BY id ASC LIMIT ?"""
    params.append(limit)
    rows = _c().execute(sql, params).fetchall()
    return [dict(r) for r in rows]
