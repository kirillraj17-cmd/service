PRAGMA foreign_keys = ON;

-- ============================================================================
-- 001_core_schema.sql
--
-- Безопасное расширение схемы для будущего core-ядра.
-- Не трогает существующие таблицы bookings, clients, parts, works и т.д.
-- Все новые таблицы имеют префикс core_.
-- ============================================================================

-- ----------------------------------------------------------------------------
-- Settings
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL DEFAULT '{}',
    description TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- ----------------------------------------------------------------------------
-- Clients / CRM base
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_clients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    legacy_client_id INTEGER,
    full_name TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    email TEXT,
    source TEXT,
    tags TEXT,
    notes TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_core_clients_phone
    ON core_clients(phone)
    WHERE phone IS NOT NULL AND phone <> '';

CREATE INDEX IF NOT EXISTS ix_core_clients_full_name
    ON core_clients(full_name);

CREATE INDEX IF NOT EXISTS ix_core_clients_legacy_client_id
    ON core_clients(legacy_client_id);

-- ----------------------------------------------------------------------------
-- Vehicles
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_vehicles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id INTEGER REFERENCES core_clients(id) ON DELETE SET NULL,
    vehicle_type TEXT NOT NULL DEFAULT '',
    model TEXT,
    year INTEGER,
    vin TEXT,
    plate TEXT,
    color TEXT,
    mileage INTEGER,
    notes TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_vehicles_client_id
    ON core_vehicles(client_id);

CREATE INDEX IF NOT EXISTS ix_core_vehicles_model
    ON core_vehicles(model);

-- ----------------------------------------------------------------------------
-- Suppliers
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_suppliers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    phone TEXT,
    email TEXT,
    address TEXT,
    inn TEXT,
    kpp TEXT,
    payment_terms TEXT,
    notes TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_core_suppliers_name
    ON core_suppliers(name);

-- ----------------------------------------------------------------------------
-- Warehouses
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_warehouses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    address TEXT,
    is_default INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_core_warehouses_name
    ON core_warehouses(name);

-- ----------------------------------------------------------------------------
-- Orders / заказ-наряды
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    number TEXT,
    booking_id INTEGER,
    lead_id INTEGER,
    client_id INTEGER REFERENCES core_clients(id) ON DELETE SET NULL,
    vehicle_id INTEGER REFERENCES core_vehicles(id) ON DELETE SET NULL,

    status TEXT NOT NULL DEFAULT 'draft',

    service_type TEXT,
    scheduled_at TEXT,
    accepted_at TEXT,
    diagnosed_at TEXT,
    estimate_sent_at TEXT,
    approved_at TEXT,
    waiting_parts_since TEXT,
    started_at TEXT,
    completed_at TEXT,
    ready_at TEXT,
    delivered_at TEXT,
    closed_at TEXT,
    cancelled_at TEXT,
    cancel_reason TEXT,

    master_id INTEGER,
    manager_id INTEGER,

    mileage INTEGER,
    work_done_text TEXT,
    parts_used_text TEXT,
    manager_comment TEXT,
    notes TEXT,

    total_amount REAL NOT NULL DEFAULT 0,
    paid_amount REAL NOT NULL DEFAULT 0,
    debt_amount REAL NOT NULL DEFAULT 0,
    cost_amount REAL NOT NULL DEFAULT 0,
    margin_amount REAL NOT NULL DEFAULT 0,

    currency TEXT NOT NULL DEFAULT 'RUB',
    warranty_until TEXT,

    version INTEGER NOT NULL DEFAULT 1,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_core_orders_number
    ON core_orders(number)
    WHERE number IS NOT NULL AND number <> '';

CREATE UNIQUE INDEX IF NOT EXISTS ux_core_orders_booking_id
    ON core_orders(booking_id)
    WHERE booking_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_core_orders_status
    ON core_orders(status);

CREATE INDEX IF NOT EXISTS ix_core_orders_client_id
    ON core_orders(client_id);

CREATE INDEX IF NOT EXISTS ix_core_orders_vehicle_id
    ON core_orders(vehicle_id);

CREATE INDEX IF NOT EXISTS ix_core_orders_master_id
    ON core_orders(master_id);

CREATE INDEX IF NOT EXISTS ix_core_orders_scheduled_at
    ON core_orders(scheduled_at);

CREATE INDEX IF NOT EXISTS ix_core_orders_created_at
    ON core_orders(created_at);

-- ----------------------------------------------------------------------------
-- Order status history
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_order_status_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES core_orders(id) ON DELETE CASCADE,
    from_status TEXT,
    to_status TEXT NOT NULL,
    actor_type TEXT NOT NULL DEFAULT 'user',
    actor_id INTEGER,
    actor_name TEXT,
    channel TEXT,
    comment TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_order_status_history_order_id
    ON core_order_status_history(order_id);

CREATE INDEX IF NOT EXISTS ix_core_order_status_history_created_at
    ON core_order_status_history(created_at);

-- ----------------------------------------------------------------------------
-- Order works
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_order_works (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES core_orders(id) ON DELETE CASCADE,

    work_code TEXT,
    work_name TEXT NOT NULL,
    category TEXT,
    model TEXT,

    norm_hours REAL NOT NULL DEFAULT 0,
    actual_hours REAL NOT NULL DEFAULT 0,

    quantity REAL NOT NULL DEFAULT 1,
    unit_price REAL NOT NULL DEFAULT 0,
    amount REAL NOT NULL DEFAULT 0,

    unit_cost REAL NOT NULL DEFAULT 0,
    cost_amount REAL NOT NULL DEFAULT 0,

    master_id INTEGER,
    status TEXT NOT NULL DEFAULT 'planned',

    started_at TEXT,
    completed_at TEXT,
    notes TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_order_works_order_id
    ON core_order_works(order_id);

CREATE INDEX IF NOT EXISTS ix_core_order_works_work_code
    ON core_order_works(work_code);

CREATE INDEX IF NOT EXISTS ix_core_order_works_master_id
    ON core_order_works(master_id);

-- ----------------------------------------------------------------------------
-- Order parts
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_order_parts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES core_orders(id) ON DELETE CASCADE,

    article TEXT,
    part_name TEXT NOT NULL,
    category TEXT,
    model TEXT,

    quantity REAL NOT NULL DEFAULT 1,
    unit_price REAL NOT NULL DEFAULT 0,
    amount REAL NOT NULL DEFAULT 0,

    unit_cost REAL NOT NULL DEFAULT 0,
    cost_amount REAL NOT NULL DEFAULT 0,

    supplier_id INTEGER REFERENCES core_suppliers(id) ON DELETE SET NULL,
    warehouse_id INTEGER REFERENCES core_warehouses(id) ON DELETE SET NULL,
    batch_id TEXT,
    stock_movement_id INTEGER,

    status TEXT NOT NULL DEFAULT 'planned',

    reserved_at TEXT,
    installed_at TEXT,
    returned_at TEXT,
    notes TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_order_parts_order_id
    ON core_order_parts(order_id);

CREATE INDEX IF NOT EXISTS ix_core_order_parts_article
    ON core_order_parts(article);

CREATE INDEX IF NOT EXISTS ix_core_order_parts_status
    ON core_order_parts(status);

-- ----------------------------------------------------------------------------
-- Leads
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT,
    status TEXT NOT NULL DEFAULT 'new',

    contact_name TEXT,
    phone TEXT,
    email TEXT,
    vehicle_info TEXT,
    intent TEXT,
    comment TEXT,

    client_id INTEGER REFERENCES core_clients(id) ON DELETE SET NULL,
    converted_client_id INTEGER REFERENCES core_clients(id) ON DELETE SET NULL,
    converted_order_id INTEGER REFERENCES core_orders(id) ON DELETE SET NULL,

    assigned_to INTEGER,
    lost_reason TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    converted_at TEXT,
    closed_at TEXT
);

CREATE INDEX IF NOT EXISTS ix_core_leads_status
    ON core_leads(status);

CREATE INDEX IF NOT EXISTS ix_core_leads_phone
    ON core_leads(phone);

CREATE INDEX IF NOT EXISTS ix_core_leads_assigned_to
    ON core_leads(assigned_to);

CREATE INDEX IF NOT EXISTS ix_core_leads_created_at
    ON core_leads(created_at);

-- ----------------------------------------------------------------------------
-- Stock movements
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_stock_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    warehouse_id INTEGER REFERENCES core_warehouses(id) ON DELETE SET NULL,
    article TEXT NOT NULL,
    part_name TEXT,

    movement_type TEXT NOT NULL,
    -- purchase_in, reserve, unreserve, consume, return_to_supplier,
    -- return_from_client, write_off, inventory_gain, inventory_loss, transfer

    quantity REAL NOT NULL,
    unit_cost REAL NOT NULL DEFAULT 0,
    unit_price REAL NOT NULL DEFAULT 0,

    order_id INTEGER REFERENCES core_orders(id) ON DELETE SET NULL,
    supplier_id INTEGER REFERENCES core_suppliers(id) ON DELETE SET NULL,
    purchase_id INTEGER,
    document_id INTEGER,
    related_movement_id INTEGER,

    actor_type TEXT NOT NULL DEFAULT 'user',
    actor_id INTEGER,
    actor_name TEXT,

    reason TEXT,
    comment TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_stock_movements_warehouse_article
    ON core_stock_movements(warehouse_id, article);

CREATE INDEX IF NOT EXISTS ix_core_stock_movements_order_id
    ON core_stock_movements(order_id);

CREATE INDEX IF NOT EXISTS ix_core_stock_movements_movement_type
    ON core_stock_movements(movement_type);

CREATE INDEX IF NOT EXISTS ix_core_stock_movements_created_at
    ON core_stock_movements(created_at);

-- ----------------------------------------------------------------------------
-- Stock balances projection
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_stock_balances (
    warehouse_id INTEGER NOT NULL REFERENCES core_warehouses(id) ON DELETE CASCADE,
    article TEXT NOT NULL,
    part_name TEXT,

    qty_on_hand REAL NOT NULL DEFAULT 0,
    qty_reserved REAL NOT NULL DEFAULT 0,
    qty_available REAL NOT NULL DEFAULT 0,

    last_movement_id INTEGER,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (warehouse_id, article)
);

CREATE INDEX IF NOT EXISTS ix_core_stock_balances_article
    ON core_stock_balances(article);

-- ----------------------------------------------------------------------------
-- Stock reservations
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_stock_reservations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES core_orders(id) ON DELETE CASCADE,
    warehouse_id INTEGER REFERENCES core_warehouses(id) ON DELETE SET NULL,
    article TEXT NOT NULL,
    part_name TEXT,
    quantity REAL NOT NULL,

    status TEXT NOT NULL DEFAULT 'reserved',
    -- reserved, consumed, released, expired

    reserved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    released_at TEXT,
    consumed_at TEXT,
    stock_movement_id INTEGER,

    comment TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_stock_reservations_order_id
    ON core_stock_reservations(order_id);

CREATE INDEX IF NOT EXISTS ix_core_stock_reservations_article
    ON core_stock_reservations(article);

CREATE INDEX IF NOT EXISTS ix_core_stock_reservations_status
    ON core_stock_reservations(status);

-- ----------------------------------------------------------------------------
-- Purchase orders
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_purchase_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    number TEXT,
    supplier_id INTEGER REFERENCES core_suppliers(id) ON DELETE SET NULL,
    warehouse_id INTEGER REFERENCES core_warehouses(id) ON DELETE SET NULL,

    status TEXT NOT NULL DEFAULT 'draft',
    -- draft, sent, partially_received, received, cancelled

    expected_at TEXT,
    received_at TEXT,
    cancelled_at TEXT,

    total_amount REAL NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'RUB',

    created_by INTEGER,
    notes TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_core_purchase_orders_number
    ON core_purchase_orders(number)
    WHERE number IS NOT NULL AND number <> '';

CREATE INDEX IF NOT EXISTS ix_core_purchase_orders_supplier_id
    ON core_purchase_orders(supplier_id);

CREATE INDEX IF NOT EXISTS ix_core_purchase_orders_status
    ON core_purchase_orders(status);

-- ----------------------------------------------------------------------------
-- Purchase items
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_purchase_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    purchase_id INTEGER NOT NULL REFERENCES core_purchase_orders(id) ON DELETE CASCADE,
    warehouse_id INTEGER REFERENCES core_warehouses(id) ON DELETE SET NULL,

    article TEXT,
    part_name TEXT NOT NULL,

    quantity REAL NOT NULL DEFAULT 0,
    received_quantity REAL NOT NULL DEFAULT 0,

    unit_cost REAL NOT NULL DEFAULT 0,
    unit_price REAL NOT NULL DEFAULT 0,
    amount REAL NOT NULL DEFAULT 0,

    supplier_article TEXT,
    batch_id TEXT,
    notes TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_purchase_items_purchase_id
    ON core_purchase_items(purchase_id);

CREATE INDEX IF NOT EXISTS ix_core_purchase_items_article
    ON core_purchase_items(article);

-- ----------------------------------------------------------------------------
-- Payments
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER REFERENCES core_orders(id) ON DELETE SET NULL,

    amount REAL NOT NULL,
    currency TEXT NOT NULL DEFAULT 'RUB',
    method TEXT NOT NULL DEFAULT 'cash',
    -- cash, card, transfer, online, credit, bonus, other

    status TEXT NOT NULL DEFAULT 'received',
    -- received, pending, failed, refunded

    received_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    received_by INTEGER,

    reference TEXT,
    comment TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_payments_order_id
    ON core_payments(order_id);

CREATE INDEX IF NOT EXISTS ix_core_payments_received_at
    ON core_payments(received_at);

CREATE INDEX IF NOT EXISTS ix_core_payments_method
    ON core_payments(method);

-- ----------------------------------------------------------------------------
-- Payment refunds
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_payment_refunds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    payment_id INTEGER NOT NULL REFERENCES core_payments(id) ON DELETE CASCADE,
    order_id INTEGER REFERENCES core_orders(id) ON DELETE SET NULL,

    amount REAL NOT NULL,
    currency TEXT NOT NULL DEFAULT 'RUB',
    reason TEXT,

    created_by INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_payment_refunds_payment_id
    ON core_payment_refunds(payment_id);

CREATE INDEX IF NOT EXISTS ix_core_payment_refunds_order_id
    ON core_payment_refunds(order_id);

-- ----------------------------------------------------------------------------
-- Expenses
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    expense_date TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    category TEXT,
    amount REAL NOT NULL,
    currency TEXT NOT NULL DEFAULT 'RUB',
    comment TEXT,
    created_by INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_expenses_expense_date
    ON core_expenses(expense_date);

CREATE INDEX IF NOT EXISTS ix_core_expenses_category
    ON core_expenses(category);

-- ----------------------------------------------------------------------------
-- Tasks
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    -- order, client, lead, part, supplier, payment, document, system

    entity_id INTEGER,
    title TEXT NOT NULL,
    description TEXT,

    assigned_to INTEGER,
    created_by INTEGER,

    due_at TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    -- open, in_progress, done, cancelled, overdue

    priority TEXT NOT NULL DEFAULT 'normal',
    -- low, normal, high, urgent

    completed_at TEXT,
    result TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_tasks_entity
    ON core_tasks(entity_type, entity_id);

CREATE INDEX IF NOT EXISTS ix_core_tasks_assigned_to
    ON core_tasks(assigned_to);

CREATE INDEX IF NOT EXISTS ix_core_tasks_status
    ON core_tasks(status);

CREATE INDEX IF NOT EXISTS ix_core_tasks_due_at
    ON core_tasks(due_at);

-- ----------------------------------------------------------------------------
-- Notes
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id INTEGER NOT NULL,

    author_type TEXT NOT NULL DEFAULT 'user',
    author_id INTEGER,
    author_name TEXT,

    text TEXT NOT NULL,
    is_pinned INTEGER NOT NULL DEFAULT 0,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_notes_entity
    ON core_notes(entity_type, entity_id);

CREATE INDEX IF NOT EXISTS ix_core_notes_created_at
    ON core_notes(created_at);

-- ----------------------------------------------------------------------------
-- Documents
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id INTEGER NOT NULL,

    doc_type TEXT NOT NULL,
    -- act, estimate, consent, warranty, invoice, photo, scan, other

    title TEXT,
    filename TEXT NOT NULL,
    mime TEXT,
    size INTEGER,
    storage_path TEXT NOT NULL,
    checksum TEXT,

    uploaded_by INTEGER,
    uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    comment TEXT
);

CREATE INDEX IF NOT EXISTS ix_core_documents_entity
    ON core_documents(entity_type, entity_id);

CREATE INDEX IF NOT EXISTS ix_core_documents_doc_type
    ON core_documents(doc_type);

-- ----------------------------------------------------------------------------
-- Audit events
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_type TEXT NOT NULL DEFAULT 'user',
    actor_id INTEGER,
    actor_name TEXT,

    action TEXT NOT NULL,
    entity_type TEXT,
    entity_id INTEGER,

    old_json TEXT,
    new_json TEXT,
    details TEXT,

    channel TEXT,
    ip TEXT,
    user_agent TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_audit_events_entity
    ON core_audit_events(entity_type, entity_id);

CREATE INDEX IF NOT EXISTS ix_core_audit_events_actor
    ON core_audit_events(actor_type, actor_id);

CREATE INDEX IF NOT EXISTS ix_core_audit_events_created_at
    ON core_audit_events(created_at);

-- ----------------------------------------------------------------------------
-- Domain events
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_domain_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    aggregate_type TEXT NOT NULL,
    aggregate_id INTEGER NOT NULL,

    payload_json TEXT NOT NULL DEFAULT '{}',
    actor_type TEXT,
    actor_id INTEGER,
    channel TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    processed_at TEXT
);

CREATE INDEX IF NOT EXISTS ix_core_domain_events_aggregate
    ON core_domain_events(aggregate_type, aggregate_id);

CREATE INDEX IF NOT EXISTS ix_core_domain_events_event_type
    ON core_domain_events(event_type);

CREATE INDEX IF NOT EXISTS ix_core_domain_events_created_at
    ON core_domain_events(created_at);

CREATE INDEX IF NOT EXISTS ix_core_domain_events_processed_at
    ON core_domain_events(processed_at);

-- ----------------------------------------------------------------------------
-- Outbox messages
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_outbox_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER REFERENCES core_domain_events(id) ON DELETE SET NULL,

    channel TEXT NOT NULL,
    -- max_bot, web_push, email, sms, telegram, whatsapp, internal

    recipient_type TEXT NOT NULL,
    -- user, chat, staff, owner, client, email, phone

    recipient_id TEXT,
    message_type TEXT NOT NULL DEFAULT 'text',
    payload_json TEXT NOT NULL DEFAULT '{}',

    status TEXT NOT NULL DEFAULT 'pending',
    -- pending, sent, failed, cancelled

    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    next_retry_at TEXT,
    sent_at TEXT,
    error TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_outbox_messages_status_retry
    ON core_outbox_messages(status, next_retry_at);

CREATE INDEX IF NOT EXISTS ix_core_outbox_messages_event_id
    ON core_outbox_messages(event_id);

CREATE INDEX IF NOT EXISTS ix_core_outbox_messages_channel
    ON core_outbox_messages(channel);

-- ----------------------------------------------------------------------------
-- Jobs
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_type TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',

    run_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    status TEXT NOT NULL DEFAULT 'pending',
    -- pending, running, done, failed, cancelled

    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    last_error TEXT,

    locked_by TEXT,
    locked_at TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS ix_core_jobs_status_run_at
    ON core_jobs(status, run_at);

CREATE INDEX IF NOT EXISTS ix_core_jobs_job_type
    ON core_jobs(job_type);

-- ----------------------------------------------------------------------------
-- Persistent dialog FSM
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_dialog_states (
    user_id INTEGER PRIMARY KEY,
    chat_id INTEGER,

    step TEXT,
    data_json TEXT NOT NULL DEFAULT '{}',

    expires_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_dialog_states_expires_at
    ON core_dialog_states(expires_at);

-- ----------------------------------------------------------------------------
-- Persistent web sessions
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_web_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    token_hash TEXT NOT NULL UNIQUE,

    data_json TEXT NOT NULL DEFAULT '{}',
    ip TEXT,
    user_agent TEXT,

    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_web_sessions_expires_at
    ON core_web_sessions(expires_at);

CREATE INDEX IF NOT EXISTS ix_core_web_sessions_user_id
    ON core_web_sessions(user_id);

-- ----------------------------------------------------------------------------
-- Idempotency keys
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_idempotency_keys (
    key TEXT PRIMARY KEY,
    resource TEXT NOT NULL,
    response_json TEXT NOT NULL DEFAULT '{}',

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TEXT
);

CREATE INDEX IF NOT EXISTS ix_core_idempotency_keys_expires_at
    ON core_idempotency_keys(expires_at);

-- ----------------------------------------------------------------------------
-- Reminders
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER REFERENCES core_orders(id) ON DELETE CASCADE,
    booking_id INTEGER,

    reminder_type TEXT NOT NULL,
    -- visit_24h, visit_1h, ready, follow_up, maintenance_due, warranty_expires

    planned_at TEXT NOT NULL,
    sent_at TEXT,

    status TEXT NOT NULL DEFAULT 'pending',
    -- pending, sent, cancelled, failed

    attempts INTEGER NOT NULL DEFAULT 0,
    error TEXT,

    payload_json TEXT NOT NULL DEFAULT '{}',

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_reminders_status_planned_at
    ON core_reminders(status, planned_at);

CREATE INDEX IF NOT EXISTS ix_core_reminders_order_id
    ON core_reminders(order_id);

CREATE INDEX IF NOT EXISTS ix_core_reminders_booking_id
    ON core_reminders(booking_id);

-- ----------------------------------------------------------------------------
-- Master compensation rules
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS core_master_compensation_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    master_id INTEGER NOT NULL,

    percent REAL NOT NULL DEFAULT 0,
    fixed_amount REAL NOT NULL DEFAULT 0,

    effective_from TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    effective_to TEXT,

    is_active INTEGER NOT NULL DEFAULT 1,
    notes TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_core_master_compensation_rules_master_id
    ON core_master_compensation_rules(master_id);

CREATE INDEX IF NOT EXISTS ix_core_master_compensation_rules_active
    ON core_master_compensation_rules(is_active);