-- Пакет 8: финансы и оплаты core-заказа.
-- Только таблица. Индексы применяются через apply_core_payments_migration.py.

CREATE TABLE IF NOT EXISTS core_payments (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id      INTEGER NOT NULL,
    direction     TEXT    NOT NULL DEFAULT 'in',
    status        TEXT    NOT NULL DEFAULT 'completed',
    amount        REAL    NOT NULL DEFAULT 0,
    currency      TEXT    NOT NULL DEFAULT 'RUB',
    method        TEXT,
    paid_at       TEXT,
    comment       TEXT,
    legacy_ref    TEXT,
    actor_type    TEXT,
    actor_id      INTEGER,
    actor_name    TEXT,
    channel       TEXT,
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL,
    FOREIGN KEY (order_id) REFERENCES core_orders(id) ON DELETE CASCADE
);