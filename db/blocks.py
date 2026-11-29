"""Работа с блокировками слотов."""
from datetime import date, datetime, time
from db.connection import _c


def create_block(d: date, t: time, duration_min: int, reason: str = "Сервис"):
    c = _c()
    cur = c.execute("""INSERT INTO service_blocks
        (block_date, block_time, duration_min, reason, created_at)
        VALUES (?,?,?,?,?)""",
                    (d.isoformat(), t.strftime("%H:%M"), duration_min, reason,
                     datetime.now().isoformat()))
    c.commit()
    return cur.lastrowid


def get_block(bid):
    row = _c().execute("SELECT * FROM service_blocks WHERE id=?", (bid,)).fetchone()
    return dict(row) if row else None


def blocks_on_date(d: date):
    rows = _c().execute("""SELECT * FROM service_blocks WHERE block_date=?
                           ORDER BY block_time""", (d.isoformat(),)).fetchall()
    return [dict(r) for r in rows]


def delete_block(bid):
    _c().execute("DELETE FROM service_blocks WHERE id=?", (bid,))
    _c().commit()


def active_block_dates():
    rows = _c().execute("""SELECT DISTINCT block_date FROM service_blocks
                           ORDER BY block_date""").fetchall()
    return [date.fromisoformat(r["block_date"]) for r in rows]
