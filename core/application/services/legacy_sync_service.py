from __future__ import annotations

from typing import Any

from core.ports.clock import Clock
from core.ports.legacy_sync import LegacySyncRepository


class LegacySyncService:
    """
    Сервис переноса старых записей bookings в новые core_orders.

    Важно:
    - не меняет старые bookings;
    - создаёт только отсутствующие core_orders;
    - идемпотентен по booking_id.
    """

    def __init__(self, repository: LegacySyncRepository, clock: Clock) -> None:
        self.repo = repository
        self.clock = clock

    def sync_missing(self, limit: int = 500) -> dict[str, Any]:
        """
        Переносит отсутствующие старые записи в core_orders.

        Возвращает сводку:
        {
            "ok": bool,
            "processed": int,
            "created": int,
            "skipped": int,
            "failed": int,
            "errors": [...]
        }
        """
        if not self.repo.legacy_bookings_table_exists():
            return {
                "ok": False,
                "error": "legacy_table_missing",
                "message": "Таблица bookings не найдена.",
                "processed": 0,
                "created": 0,
                "skipped": 0,
                "failed": 0,
                "errors": [],
            }

        rows = self.repo.get_missing_bookings(limit=limit)

        created = 0
        skipped = 0
        failed = 0
        errors: list[dict[str, Any]] = []

        now = self.clock.now()

        for row in rows:
            booking_id = row.get("id")

            try:
                order_id = self.repo.create_core_order_from_booking(row, now)

                if order_id is None:
                    skipped += 1
                else:
                    created += 1

            except Exception as exc:
                failed += 1
                errors.append({
                    "booking_id": booking_id,
                    "error": str(exc),
                })

        return {
            "ok": failed == 0,
            "processed": len(rows),
            "created": created,
            "skipped": skipped,
            "failed": failed,
            "errors": errors[:20],
        }