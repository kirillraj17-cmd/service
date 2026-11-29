"""Работа с пользователями веб-интерфейса."""
from datetime import datetime
from db.connection import _c


def get_by_username(username: str) -> dict | None:
    row = _c().execute(
        "SELECT * FROM web_users WHERE username=?", (username.lower(),)
    ).fetchone()
    return dict(row) if row else None


def get_by_id(uid: int) -> dict | None:
    row = _c().execute("SELECT * FROM web_users WHERE id=?", (uid,)).fetchone()
    return dict(row) if row else None


def list_users() -> list[dict]:
    return [dict(r) for r in _c().execute(
        "SELECT * FROM web_users ORDER BY role, username"
    ).fetchall()]


def create(username: str, password_hash: str, role: str,
           linked_user_id: int | None = None) -> int:
    cur = _c().execute("""
        INSERT INTO web_users (username, password_hash, role, linked_user_id, is_active, created_at)
        VALUES (?,?,?,?,1,?)
    """, (username.lower(), password_hash, role, linked_user_id,
          datetime.now().isoformat()))
    _c().commit()
    return cur.lastrowid


def update_password(username: str, password_hash: str) -> None:
    _c().execute("UPDATE web_users SET password_hash=? WHERE username=?",
                 (password_hash, username.lower()))
    _c().commit()


def update_password_by_id(uid: int, password_hash: str) -> None:
    _c().execute("UPDATE web_users SET password_hash=? WHERE id=?",
                 (password_hash, uid))
    _c().commit()


def update_user(uid: int, role: str, linked_user_id: int | None,
                is_active: bool) -> None:
    _c().execute("""
        UPDATE web_users SET role=?, linked_user_id=?, is_active=?
        WHERE id=?
    """, (role, linked_user_id, 1 if is_active else 0, uid))
    _c().commit()


def set_active(username: str, active: bool) -> None:
    _c().execute("UPDATE web_users SET is_active=? WHERE username=?",
                 (1 if active else 0, username.lower()))
    _c().commit()


def delete(username: str) -> None:
    _c().execute("DELETE FROM web_users WHERE username=?", (username.lower(),))
    _c().commit()


def delete_by_id(uid: int) -> None:
    _c().execute("DELETE FROM web_users WHERE id=?", (uid,))
    _c().commit()


def has_any_owner() -> bool:
    row = _c().execute(
        "SELECT 1 FROM web_users WHERE role='owner' AND is_active=1 LIMIT 1"
    ).fetchone()
    return row is not None


def count_owners(exclude_id: int | None = None) -> int:
    if exclude_id:
        row = _c().execute(
            "SELECT COUNT(*) AS n FROM web_users WHERE role='owner' AND is_active=1 AND id != ?",
            (exclude_id,)
        ).fetchone()
    else:
        row = _c().execute(
            "SELECT COUNT(*) AS n FROM web_users WHERE role='owner' AND is_active=1"
        ).fetchone()
    return row["n"] if row else 0