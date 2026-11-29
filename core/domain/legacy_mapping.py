from __future__ import annotations

# ============================================================================
# Маппинг старых статусов bookings в новые статусы core_orders.
#
# Старые статусы по коду/логам:
# - confirmed
# - approved
# - in_progress
# - completed
# - cancelled
#
# Новые статусы:
# - draft
# - confirmed
# - approved
# - in_progress
# - completed
# - cancelled
# ============================================================================

STATUS_MAP: dict[str, str] = {
    "confirmed": "confirmed",
    "approved": "approved",
    "in_progress": "in_progress",
    "completed": "completed",
    "cancelled": "cancelled",
}

DEFAULT_STATUS = "draft"


def map_legacy_status(value: object) -> str:
    """
    Безопасно приводит старый статус к новому.

    Если статус неизвестен — возвращает draft, чтобы не ронять перенос.
    """
    if value is None:
        return DEFAULT_STATUS

    raw = str(value).strip().lower()
    return STATUS_MAP.get(raw, DEFAULT_STATUS)