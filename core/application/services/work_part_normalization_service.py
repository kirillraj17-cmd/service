from __future__ import annotations

from datetime import datetime
from typing import Any

from core.domain.parsers import ParsedItem, parse_items
from core.infrastructure.repositories.sqlite_work_part_normalization_repository import (
    SqliteWorkPartNormalizationRepository,
)


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _norm_hour_price() -> float:
    """
    Пытается взять NORM_HOUR_PRICE из config.
    Если не удалось — использует 3000 как значение по умолчанию.
    """
    try:
        import config  # type: ignore
        value = getattr(config, "NORM_HOUR_PRICE", 3000)
        return _to_float(value, 3000.0)
    except Exception:
        return 3000.0


def _work_status(order_status: str | None) -> str:
    status = str(order_status or "").strip().lower()

    if status == "completed":
        return "completed"
    if status == "in_progress":
        return "in_progress"
    if status == "cancelled":
        return "cancelled"

    return "planned"


def _part_status(order_status: str | None) -> str:
    status = str(order_status or "").strip().lower()

    if status == "completed":
        return "installed"
    if status in ("approved", "in_progress"):
        return "reserved"
    if status == "cancelled":
        return "cancelled"

    return "planned"


class WorkPartNormalizationService:
    """
    Сервис нормализации текстовых работ/запчастей core-заказа
    в таблицы core_order_works и core_order_parts.
    """

    def __init__(
        self,
        repository: SqliteWorkPartNormalizationRepository | None = None,
    ) -> None:
        self.repo = repository or SqliteWorkPartNormalizationRepository()

    # ------------------------------------------------------------------------
    # Prepare rows
    # ------------------------------------------------------------------------

    def _prepare_work_rows(
        self,
        items: list[ParsedItem],
        order: dict[str, Any],
    ) -> list[dict[str, Any]]:
        status = _work_status(order.get("status"))
        master_id = order.get("master_id")
        rows: list[dict[str, Any]] = []

        for item in items:
            catalog = self.repo.lookup_work(item.name) or {}

            work_name = item.name or catalog.get("name") or item.raw
            work_code = catalog.get("code")
            category = catalog.get("category")
            model = catalog.get("model")

            norm_hours = _to_float(catalog.get("norm_hours"))
            quantity = item.quantity if item.quantity > 0 else 1.0

            unit_price = item.price
            if unit_price <= 0:
                unit_price = _to_float(catalog.get("price"))

            # Если цены нет, но есть нормо-часы — считаем по NORM_HOUR_PRICE.
            if unit_price <= 0 and norm_hours > 0:
                unit_price = norm_hours * _norm_hour_price()

            amount = unit_price * quantity
            unit_cost = _to_float(catalog.get("cost"))
            cost_amount = unit_cost * quantity

            rows.append(
                {
                    "work_code": work_code,
                    "work_name": work_name,
                    "category": category,
                    "model": model,
                    "norm_hours": norm_hours,
                    "actual_hours": 0.0,
                    "quantity": quantity,
                    "unit_price": unit_price,
                    "amount": amount,
                    "unit_cost": unit_cost,
                    "cost_amount": cost_amount,
                    "master_id": master_id,
                    "status": status,
                    "notes": None,
                }
            )

        return rows

    def _prepare_part_rows(
        self,
        items: list[ParsedItem],
        order: dict[str, Any],
    ) -> list[dict[str, Any]]:
        status = _part_status(order.get("status"))
        rows: list[dict[str, Any]] = []

        for item in items:
            catalog = self.repo.lookup_part(item.name) or {}

            part_name = item.name or catalog.get("name") or item.raw
            article = catalog.get("article")

            category = catalog.get("category") or catalog.get("part_category")
            model = catalog.get("model")

            quantity = item.quantity if item.quantity > 0 else 1.0

            unit_price = item.price
            if unit_price <= 0:
                unit_price = _to_float(catalog.get("price"))

            amount = unit_price * quantity
            unit_cost = _to_float(catalog.get("cost"))
            cost_amount = unit_cost * quantity

            rows.append(
                {
                    "article": article,
                    "part_name": part_name,
                    "category": category,
                    "model": model,
                    "quantity": quantity,
                    "unit_price": unit_price,
                    "amount": amount,
                    "unit_cost": unit_cost,
                    "cost_amount": cost_amount,
                    "supplier_id": None,
                    "warehouse_id": None,
                    "batch_id": None,
                    "status": status,
                    "notes": None,
                }
            )

        return rows

    # ------------------------------------------------------------------------
    # Normalize one order
    # ------------------------------------------------------------------------

    def normalize_order(
        self,
        order_id: int,
        force: bool = False,
        recalc: bool = False,
    ) -> dict[str, Any]:
        order = self.repo.get_order(int(order_id))

        if not order:
            return {
                "ok": False,
                "error": "order_not_found",
                "order_id": int(order_id),
            }

        now = datetime.now()

        work_items = parse_items(order.get("work_done_text"))
        part_items = parse_items(order.get("parts_used_text"))

        existing_works = self.repo.count_works(order_id)
        existing_parts = self.repo.count_parts(order_id)

        summary: dict[str, Any] = {
            "ok": True,
            "order_id": int(order_id),
            "booking_id": order.get("booking_id"),
            "status": order.get("status"),
            "work_items_parsed": len(work_items),
            "part_items_parsed": len(part_items),
            "existing_works": existing_works,
            "existing_parts": existing_parts,
            "works_created": 0,
            "parts_created": 0,
            "works_skipped": 0,
            "parts_skipped": 0,
            "works_replaced": False,
            "parts_replaced": False,
            "recalculated": False,
        }

        # Works
        if work_items:
            if force or existing_works == 0:
                rows = self._prepare_work_rows(work_items, order)
                created = self.repo.replace_works(order_id, rows, now)
                summary["works_created"] = created
                summary["works_replaced"] = existing_works > 0
            else:
                summary["works_skipped"] = len(work_items)
        else:
            summary["works_skipped"] = existing_works

        # Parts
        if part_items:
            if force or existing_parts == 0:
                rows = self._prepare_part_rows(part_items, order)
                created = self.repo.replace_parts(order_id, rows, now)
                summary["parts_created"] = created
                summary["parts_replaced"] = existing_parts > 0
            else:
                summary["parts_skipped"] = len(part_items)
        else:
            summary["parts_skipped"] = existing_parts

        # Recalc
        if recalc:
            if self.repo.count_works(order_id) > 0 or self.repo.count_parts(order_id) > 0:
                summary["recalculated"] = self.repo.recalc_totals(order_id, now)

        return summary

    # ------------------------------------------------------------------------
    # Normalize many
    # ------------------------------------------------------------------------

    def normalize_many(
        self,
        limit: int = 1000,
        force: bool = False,
        recalc: bool = False,
    ) -> dict[str, Any]:
        order_ids = self.repo.list_candidate_order_ids(limit=limit, force=force)

        total = len(order_ids)
        processed = 0
        failed = 0

        works_created = 0
        parts_created = 0
        works_skipped = 0
        parts_skipped = 0
        recalculated = 0

        errors: list[dict[str, Any]] = []

        for order_id in order_ids:
            try:
                result = self.normalize_order(
                    order_id=order_id,
                    force=force,
                    recalc=recalc,
                )

                if not result.get("ok"):
                    failed += 1
                    errors.append(result)
                    continue

                processed += 1
                works_created += int(result.get("works_created") or 0)
                parts_created += int(result.get("parts_created") or 0)
                works_skipped += int(result.get("works_skipped") or 0)
                parts_skipped += int(result.get("parts_skipped") or 0)

                if result.get("recalculated"):
                    recalculated += 1

            except Exception as exc:
                failed += 1
                errors.append(
                    {
                        "ok": False,
                        "error": "exception",
                        "order_id": order_id,
                        "message": str(exc),
                    }
                )

        return {
            "ok": failed == 0,
            "total_candidates": total,
            "processed": processed,
            "failed": failed,
            "works_created": works_created,
            "parts_created": parts_created,
            "works_skipped": works_skipped,
            "parts_skipped": parts_skipped,
            "recalculated": recalculated,
            "errors": errors[:20],
        }

    # ------------------------------------------------------------------------
    # Recalculate all already normalized orders
    # ------------------------------------------------------------------------

    def recalc_all(
        self,
        limit: int = 100000,
    ) -> dict[str, Any]:
        """
        Пересчитывает суммы для всех заказов, у которых уже есть
        нормализованные работы или запчасти.

        Не изменяет сами строки core_order_works / core_order_parts.
        """
        order_ids = self.repo.list_order_ids_with_normalized(limit=limit)

        total = len(order_ids)
        processed = 0
        failed = 0
        skipped = 0

        errors: list[dict[str, Any]] = []

        now = datetime.now()

        for order_id in order_ids:
            try:
                ok = self.repo.recalc_totals(order_id, now)

                if ok:
                    processed += 1
                else:
                    skipped += 1

            except Exception as exc:
                failed += 1
                errors.append(
                    {
                        "ok": False,
                        "error": "exception",
                        "order_id": order_id,
                        "message": str(exc),
                    }
                )

        return {
            "ok": failed == 0,
            "total_candidates": total,
            "processed": processed,
            "skipped": skipped,
            "failed": failed,
            "errors": errors[:20],
        }

    # ------------------------------------------------------------------------
    # Dry run
    # ------------------------------------------------------------------------

    def preview_order(self, order_id: int) -> dict[str, Any]:
        order = self.repo.get_order(int(order_id))

        if not order:
            return {
                "ok": False,
                "error": "order_not_found",
                "order_id": int(order_id),
            }

        work_items = parse_items(order.get("work_done_text"))
        part_items = parse_items(order.get("parts_used_text"))

        return {
            "ok": True,
            "order_id": int(order_id),
            "booking_id": order.get("booking_id"),
            "status": order.get("status"),
            "work_done_text": order.get("work_done_text"),
            "parts_used_text": order.get("parts_used_text"),
            "existing_works": self.repo.count_works(order_id),
            "existing_parts": self.repo.count_parts(order_id),
            "parsed_works": [
                {
                    "name": item.name,
                    "price": item.price,
                    "quantity": item.quantity,
                    "raw": item.raw,
                }
                for item in work_items
            ],
            "parsed_parts": [
                {
                    "name": item.name,
                    "price": item.price,
                    "quantity": item.quantity,
                    "raw": item.raw,
                }
                for item in part_items
            ],
        }

    def preview_many(self, limit: int = 50, force: bool = False) -> list[dict[str, Any]]:
        order_ids = self.repo.list_candidate_order_ids(limit=limit, force=force)
        return [self.preview_order(order_id) for order_id in order_ids]