"""Работа с клиентами."""
from datetime import datetime
from typing import Any, Optional

from db.connection import _c

_ALLOWED_CLIENT_COLUMNS = {
    "full_name", "vehicle_type", "user_id", "chat_id",
    "last_visit", "last_reminder_sent", "created_at",
    "vin", "engine_no", "vehicle_year",
}


def upsert_client(phone: str, full_name: str, vehicle_type: str,
                  user_id: int | None = None, chat_id: int | None = None) -> None:
    c = _c()
    existing = c.execute("SELECT * FROM clients WHERE phone=?", (phone,)).fetchone()
    if existing:
        c.execute("""UPDATE clients SET full_name=?, vehicle_type=?,
                     user_id=COALESCE(?, user_id), chat_id=COALESCE(?, chat_id) WHERE phone=?""",
                  (full_name, vehicle_type, user_id, chat_id, phone))
    else:
        c.execute("""INSERT INTO clients (phone, full_name, vehicle_type, user_id, chat_id, created_at)
                     VALUES (?,?,?,?,?,?)""",
                  (phone, full_name, vehicle_type, user_id, chat_id, datetime.now().isoformat()))
    c.commit()


def update_client(phone: str, **kw: Any) -> None:
    if not kw:
        return
    bad_keys = set(kw) - _ALLOWED_CLIENT_COLUMNS
    if bad_keys:
        raise ValueError(f"Unknown columns: {bad_keys}")
    keys = ", ".join(f"{k}=?" for k in kw)
    _c().execute(f"UPDATE clients SET {keys} WHERE phone=?", (*kw.values(), phone))
    _c().commit()


def get_client(phone: str) -> Optional[dict[str, Any]]:
    row = _c().execute("SELECT * FROM clients WHERE phone=?", (phone,)).fetchone()
    return dict(row) if row else None


def get_client_by_user(user_id: int) -> Optional[dict[str, Any]]:
    row = _c().execute("SELECT * FROM clients WHERE user_id=?", (user_id,)).fetchone()
    return dict(row) if row else None


def all_clients() -> list[dict[str, Any]]:
    return [dict(r) for r in _c().execute("SELECT * FROM clients ORDER BY full_name").fetchall()]


def delete_client(phone: str) -> None:
    c = _c()
    c.execute("DELETE FROM bookings WHERE phone=?", (phone,))
    c.execute("DELETE FROM feedback WHERE user_id IN (SELECT user_id FROM clients WHERE phone=?)", (phone,))
    c.execute("DELETE FROM clients WHERE phone=?", (phone,))
    c.commit()


def delete_client_bookings(phone: str) -> None:
    _c().execute("DELETE FROM bookings WHERE phone=?", (phone,))
    _c().commit()


def find_client_by_phone(phone_part: str) -> list[dict[str, Any]]:
    rows = _c().execute("""SELECT * FROM clients WHERE phone LIKE ?
                           ORDER BY full_name LIMIT 10""", (f"%{phone_part}%",)).fetchall()
    return [dict(r) for r in rows]


def find_client_by_name(name_part: str) -> list[dict[str, Any]]:
    rows = _c().execute("""SELECT * FROM clients WHERE full_name LIKE ?
                           ORDER BY full_name LIMIT 10""", (f"%{name_part}%",)).fetchall()
    return [dict(r) for r in rows]


def clients_due_maintenance(days: int, cooldown_days: int = 30) -> list[dict[str, Any]]:
    from datetime import date
    rows = _c().execute("""
        SELECT c.user_id, c.full_name, c.phone, c.vehicle_type,
               c.last_reminder_sent,
               MAX(b.booking_date) AS last_date
        FROM clients c
        JOIN bookings b ON b.phone = c.phone
        WHERE b.status='completed' AND c.user_id > 0
        GROUP BY c.phone, c.user_id, c.full_name, c.vehicle_type,
                 c.last_reminder_sent
    """).fetchall()
    out: list[dict[str, Any]] = []
    today = date.today()
    for r in rows:
        if not r["last_date"]:
            continue
        ld = date.fromisoformat(r["last_date"])
        days_since = (today - ld).days
        if days_since < days:
            continue
        lrs = r["last_reminder_sent"]
        if lrs:
            try:
                last_sent = datetime.fromisoformat(lrs)
                if (datetime.now() - last_sent).days < cooldown_days:
                    continue
            except Exception:
                pass
        out.append({
            "user_id": r["user_id"],
            "full_name": r["full_name"],
            "phone": r["phone"],
            "vehicle_type": r["vehicle_type"],
            "last_date": r["last_date"],
            "days_since": days_since,
        })
    return out


def mark_reminder_sent(user_id: int) -> None:
    _c().execute("UPDATE clients SET last_reminder_sent=? WHERE user_id=?",
                 (datetime.now().isoformat(), user_id))
    _c().commit()


def set_chat_id(user_id: int, chat_id: int) -> None:
    c = _c()
    c.execute("INSERT OR REPLACE INTO user_chats (user_id, chat_id) VALUES (?,?)",
              (user_id, chat_id))
    c.commit()


def get_chat_id(user_id: int) -> int | None:
    row = _c().execute("SELECT chat_id FROM user_chats WHERE user_id=?", (user_id,)).fetchone()
    return row["chat_id"] if row else None

