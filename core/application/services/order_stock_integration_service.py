from __future__ import annotations

from datetime import datetime
from typing import Any

from core.application.services.stock_service import StockService
from core.infrastructure.repositories.sqlite_order_stock_repository import (
    SqliteOrderStockRepository,
)


EPS = 1e-6


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_int(value: Any) -> int | None:
    try:
        if value is None or value == "":
            return None
        return int(float(value))
    except (TypeError, ValueError):
        return None


class OrderStockIntegrationService:
    """
    Сервис интеграции core-заказа и склада.

    Поведение:
    - approved / in_progress -> резервирует недостающие запчасти;
    - completed -> списывает запчасти со склада;
    - cancelled -> снимает активные резервы заказа.

    Важно:
    - работают только запчасти с заполненным article;
    - операции идемпотентны насколько это возможно;
    - ошибки складских операций не должны ронять заказ.
    """

    def __init__(
        self,
        repository: SqliteOrderStockRepository | None = None,
        stock_service: StockService | None = None,
    ) -> None:
        self.repo = repository or SqliteOrderStockRepository()
        self.stock = stock_service or StockService()

    # ------------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------------

    def sync_order(
        self,
        order_id: int,
        dry_run: bool = False,
        actor_type: str = "system",
        actor_id: int | None = None,
        channel: str = "stock_integration",
    ) -> dict[str, Any]:
        order = self.repo.get_order(int(order_id))

        if not order:
            return {
                "ok": False,
                "error": "order_not_found",
                "order_id": int(order_id),
            }

        status = str(order.get("status") or "").strip().lower()

        if status in {"approved", "in_progress"}:
            return self._reserve_order(
                order=order,
                dry_run=dry_run,
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
            )

        if status == "completed":
            return self._consume_order(
                order=order,
                dry_run=dry_run,
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
            )

        if status == "cancelled":
            return self._release_order(
                order=order,
                dry_run=dry_run,
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
            )

        return self._base_summary(
            order=order,
            action="none",
            dry_run=dry_run,
        )

    def sync_order_by_booking_id(
        self,
        booking_id: int,
        dry_run: bool = False,
        actor_type: str = "system",
        actor_id: int | None = None,
        channel: str = "stock_integration",
    ) -> dict[str, Any]:
        order = self.repo.get_order_by_booking_id(int(booking_id))

        if not order:
            return {
                "ok": False,
                "error": "order_not_found",
                "booking_id": int(booking_id),
            }

        return self.sync_order(
            order_id=int(order["id"]),
            dry_run=dry_run,
            actor_type=actor_type,
            actor_id=actor_id,
            channel=channel,
        )

    def sync_many(
        self,
        limit: int = 1000,
        dry_run: bool = False,
        actor_type: str = "system",
        actor_id: int | None = None,
        channel: str = "stock_integration",
    ) -> dict[str, Any]:
        order_ids = self.repo.list_candidate_order_ids(limit=limit)

        summary: dict[str, Any] = {
            "ok": True,
            "dry_run": dry_run,
            "total_candidates": len(order_ids),
            "processed": 0,
            "failed": 0,
            "reserved": 0,
            "consumed": 0,
            "released": 0,
            "reserve_failed": 0,
            "consume_failed": 0,
            "release_failed": 0,
            "errors": [],
        }

        for order_id in order_ids:
            try:
                result = self.sync_order(
                    order_id=order_id,
                    dry_run=dry_run,
                    actor_type=actor_type,
                    actor_id=actor_id,
                    channel=channel,
                )

                if result.get("ok"):
                    summary["processed"] += 1
                else:
                    summary["failed"] += 1
                    summary["errors"].append({
                        "order_id": order_id,
                        "error": result.get("error"),
                        "message": result.get("message"),
                    })

                summary["reserved"] += int(result.get("reserved") or 0)
                summary["consumed"] += int(result.get("consumed") or 0)
                summary["released"] += int(result.get("released") or 0)
                summary["reserve_failed"] += int(result.get("reserve_failed") or 0)
                summary["consume_failed"] += int(result.get("consume_failed") or 0)
                summary["release_failed"] += int(result.get("release_failed") or 0)

                for err in result.get("errors") or []:
                    summary["errors"].append({
                        "order_id": order_id,
                        **err,
                    })

            except Exception as exc:
                summary["failed"] += 1
                summary["errors"].append({
                    "order_id": order_id,
                    "error": "exception",
                    "message": str(exc),
                })

        summary["ok"] = summary["failed"] == 0
        summary["errors"] = summary["errors"][:50]

        return summary

    def status(self) -> dict[str, Any]:
        return self.repo.status_counts()

    # ------------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------------

    @staticmethod
    def _now() -> datetime:
        return datetime.now()

    @staticmethod
    def _base_summary(
        order: dict[str, Any],
        action: str,
        dry_run: bool,
    ) -> dict[str, Any]:
        return {
            "ok": True,
            "action": action,
            "dry_run": dry_run,
            "order_id": int(order.get("id") or 0),
            "booking_id": order.get("booking_id"),
            "status": order.get("status"),
            "parts_total": 0,
            "reserved": 0,
            "consumed": 0,
            "released": 0,
            "planned": 0,
            "skipped": 0,
            "reserve_failed": 0,
            "consume_failed": 0,
            "release_failed": 0,
            "errors": [],
            "details": [],
        }

    # ------------------------------------------------------------------------
    # Reserve
    # ------------------------------------------------------------------------

    def _reserve_order(
        self,
        order: dict[str, Any],
        dry_run: bool,
        actor_type: str,
        actor_id: int | None,
        channel: str,
    ) -> dict[str, Any]:
        order_id = int(order["id"])
        now = self._now()

        summary = self._base_summary(order, action="reserve", dry_run=dry_run)
        parts = self.repo.list_order_parts(order_id)
        summary["parts_total"] = len(parts)

        for part in parts:
            part_id = _to_int(part.get("id"))
            article = str(part.get("article") or "").strip()
            part_name = str(part.get("part_name") or "").strip() or None

            quantity = _to_float(part.get("quantity"))
            unit_price = _to_float(part.get("unit_price"))
            unit_cost = _to_float(part.get("unit_cost"))

            if part_id is None:
                summary["skipped"] += 1
                continue

            if not article:
                summary["skipped"] += 1
                continue

            if quantity <= EPS:
                summary["skipped"] += 1
                continue

            active_reserved = self.repo.get_active_reserved_qty(order_id, article)
            need = quantity - active_reserved

            if need <= EPS:
                if not dry_run:
                    self.repo.update_part_reserved(part_id, now)
                summary["skipped"] += 1
                summary["details"].append({
                    "part_id": part_id,
                    "article": article,
                    "result": "already_reserved",
                    "active_reserved": active_reserved,
                    "required": quantity,
                })
                continue

            if dry_run:
                summary["planned"] += 1
                summary["details"].append({
                    "part_id": part_id,
                    "article": article,
                    "result": "planned_reserve",
                    "quantity": need,
                })
                continue

            result = self.stock.reserve(
                order_id=order_id,
                article=article,
                quantity=need,
                part_name=part_name,
                unit_cost=unit_cost,
                unit_price=unit_price,
                actor_type=actor_type,
                actor_id=actor_id,
                comment="auto reserve from core order",
            )

            if result.ok:
                self.repo.update_part_reserved(part_id, now)
                summary["reserved"] += 1
                summary["details"].append({
                    "part_id": part_id,
                    "article": article,
                    "result": "reserved",
                    "quantity": need,
                })
            else:
                summary["reserve_failed"] += 1
                error = result.error
                summary["errors"].append({
                    "part_id": part_id,
                    "article": article,
                    "error": error.code if error else "reserve_failed",
                    "message": error.message if error else "Не удалось зарезервировать запчасть",
                    "details": error.details if error else {},
                })

        if not dry_run and (summary["reserved"] or summary["reserve_failed"]):
            payload = {
                "order_id": order_id,
                "action": "reserve",
                "reserved": summary["reserved"],
                "reserve_failed": summary["reserve_failed"],
                "skipped": summary["skipped"],
                "errors": summary["errors"][:20],
            }

            self.repo.write_event(
                order_id=order_id,
                event_type="order.stock_reserved",
                payload=payload,
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
                now=now,
            )

            self.repo.write_audit(
                order_id=order_id,
                action="order.stock_reserved",
                details=payload,
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
                now=now,
            )

        summary["ok"] = summary["reserve_failed"] == 0
        return summary

    # ------------------------------------------------------------------------
    # Consume
    # ------------------------------------------------------------------------

    def _consume_order(
        self,
        order: dict[str, Any],
        dry_run: bool,
        actor_type: str,
        actor_id: int | None,
        channel: str,
    ) -> dict[str, Any]:
        order_id = int(order["id"])
        now = self._now()

        summary = self._base_summary(order, action="consume", dry_run=dry_run)
        parts = self.repo.list_order_parts(order_id)
        summary["parts_total"] = len(parts)

        for part in parts:
            part_id = _to_int(part.get("id"))
            article = str(part.get("article") or "").strip()
            part_name = str(part.get("part_name") or "").strip() or None
            status = str(part.get("status") or "").strip().lower()

            quantity = _to_float(part.get("quantity"))
            unit_price = _to_float(part.get("unit_price"))
            unit_cost = _to_float(part.get("unit_cost"))

            if part_id is None:
                summary["skipped"] += 1
                continue

            if not article:
                summary["skipped"] += 1
                continue

            if quantity <= EPS:
                summary["skipped"] += 1
                continue

            if status in {"installed", "consumed", "returned"}:
                summary["skipped"] += 1
                summary["details"].append({
                    "part_id": part_id,
                    "article": article,
                    "result": "already_consumed",
                    "status": status,
                })
                continue

            if dry_run:
                summary["planned"] += 1
                summary["details"].append({
                    "part_id": part_id,
                    "article": article,
                    "result": "planned_consume",
                    "quantity": quantity,
                })
                continue

            result = self.stock.consume(
                order_id=order_id,
                article=article,
                quantity=quantity,
                part_name=part_name,
                unit_cost=unit_cost,
                unit_price=unit_price,
                actor_type=actor_type,
                actor_id=actor_id,
                comment="auto consume from core order completion",
            )

            if result.ok:
                self.repo.update_part_installed(part_id, now)
                summary["consumed"] += 1
                summary["details"].append({
                    "part_id": part_id,
                    "article": article,
                    "result": "consumed",
                    "quantity": quantity,
                })
            else:
                summary["consume_failed"] += 1
                error = result.error
                summary["errors"].append({
                    "part_id": part_id,
                    "article": article,
                    "error": error.code if error else "consume_failed",
                    "message": error.message if error else "Не удалось списать запчасть",
                    "details": error.details if error else {},
                })

        if not dry_run and (summary["consumed"] or summary["consume_failed"]):
            payload = {
                "order_id": order_id,
                "action": "consume",
                "consumed": summary["consumed"],
                "consume_failed": summary["consume_failed"],
                "skipped": summary["skipped"],
                "errors": summary["errors"][:20],
            }

            self.repo.write_event(
                order_id=order_id,
                event_type="order.stock_consumed",
                payload=payload,
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
                now=now,
            )

            self.repo.write_audit(
                order_id=order_id,
                action="order.stock_consumed",
                details=payload,
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
                now=now,
            )

        summary["ok"] = summary["consume_failed"] == 0
        return summary

    # ------------------------------------------------------------------------
    # Release
    # ------------------------------------------------------------------------

    def _release_order(
        self,
        order: dict[str, Any],
        dry_run: bool,
        actor_type: str,
        actor_id: int | None,
        channel: str,
    ) -> dict[str, Any]:
        order_id = int(order["id"])
        now = self._now()

        summary = self._base_summary(order, action="release", dry_run=dry_run)

        reservations = self.repo.list_active_reservations(order_id)
        summary["parts_total"] = len(reservations)

        for row in reservations:
            article = str(row.get("article") or "").strip()
            quantity = _to_float(row.get("quantity"))

            if not article:
                summary["skipped"] += 1
                continue

            if quantity <= EPS:
                summary["skipped"] += 1
                continue

            if dry_run:
                summary["planned"] += 1
                summary["details"].append({
                    "article": article,
                    "result": "planned_release",
                    "quantity": quantity,
                })
                continue

            result = self.stock.unreserve(
                order_id=order_id,
                article=article,
                quantity=quantity,
                actor_type=actor_type,
                actor_id=actor_id,
                comment="auto release from core order cancellation",
            )

            if result.ok:
                summary["released"] += 1
                summary["details"].append({
                    "article": article,
                    "result": "released",
                    "quantity": quantity,
                })
            else:
                summary["release_failed"] += 1
                error = result.error
                summary["errors"].append({
                    "article": article,
                    "error": error.code if error else "release_failed",
                    "message": error.message if error else "Не удалось снять резерв",
                    "details": error.details if error else {},
                })

        if not dry_run:
            parts = self.repo.list_order_parts(order_id)

            for part in parts:
                part_id = _to_int(part.get("id"))
                status = str(part.get("status") or "").strip().lower()

                if part_id is None:
                    continue

                if status in {"installed", "consumed", "returned"}:
                    continue

                self.repo.update_part_cancelled(part_id, now)

        if not dry_run and (summary["released"] or summary["release_failed"]):
            payload = {
                "order_id": order_id,
                "action": "release",
                "released": summary["released"],
                "release_failed": summary["release_failed"],
                "skipped": summary["skipped"],
                "errors": summary["errors"][:20],
            }

            self.repo.write_event(
                order_id=order_id,
                event_type="order.stock_released",
                payload=payload,
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
                now=now,
            )

            self.repo.write_audit(
                order_id=order_id,
                action="order.stock_released",
                details=payload,
                actor_type=actor_type,
                actor_id=actor_id,
                channel=channel,
                now=now,
            )

        summary["ok"] = summary["release_failed"] == 0
        return summary