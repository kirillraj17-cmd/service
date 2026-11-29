from __future__ import annotations

from datetime import datetime
from typing import Any

from core.domain.common import Error, Result
from core.infrastructure.adapters.system_clock import SystemClock
from core.infrastructure.repositories.sqlite_payments_repository import (
    SqlitePaymentsRepository,
)


EPS = 1e-6
VALID_DIRECTIONS = {"in", "out"}
VALID_STATUSES = {"completed", "pending", "void"}


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


class PaymentService:
    """Прикладной сервис оплат core-заказа."""

    def __init__(self, repository: SqlitePaymentsRepository | None = None,
                 clock: SystemClock | None = None) -> None:
        self.repo = repository or SqlitePaymentsRepository()
        self.clock = clock or SystemClock()

    def _now(self) -> datetime:
        return self.clock.now()

    @staticmethod
    def _validate_amount(amount: Any) -> tuple[float, Error | None]:
        try:
            val = float(amount)
        except (TypeError, ValueError):
            return 0.0, Error("invalid_amount", "Сумма должна быть числом")
        if val <= EPS:
            return 0.0, Error("invalid_amount", "Сумма должна быть больше нуля")
        return val, None

    # ---------------------------------------------------------- queries
    def status(self) -> dict[str, Any]:
        return self.repo.status_counts()

    def list_payments(self, order_id: int) -> list[dict[str, Any]]:
        return self.repo.list_payments(int(order_id))

    def list_all(self, **filters) -> dict[str, Any]:
        return self.repo.list_all_payments(**filters)

    def get_order(self, order_id: int) -> dict[str, Any] | None:
        return self.repo.get_order(int(order_id))

    # ---------------------------------------------------------- mutations
    def add_payment(self, *, order_id: Any, amount: Any, direction: str = "in",
                    status: str = "completed", currency: str = "RUB",
                    method: str | None = "cash", paid_at: str | None = None,
                    comment: str | None = None, legacy_ref: str | None = None,
                    actor_type: str = "system", actor_id: int | None = None,
                    actor_name: str | None = None, channel: str = "payments") -> Result[dict[str, Any]]:
        oid = _to_int(order_id)
        if oid is None or oid <= 0:
            return Result.failure(Error("order_required", "Некорректный order_id"))
        if not self.repo.get_order(oid):
            return Result.failure(Error("order_not_found", f"Заказ {oid} не найден"))

        direction = str(direction or "in").strip().lower()
        if direction not in VALID_DIRECTIONS:
            return Result.failure(Error("invalid_direction", "direction должен быть in или out"))
        status = str(status or "completed").strip().lower()
        if status not in VALID_STATUSES:
            return Result.failure(Error("invalid_status", "status должен быть completed/pending/void"))

        val, err = self._validate_amount(amount)
        if err:
            return Result.failure(err)

        now = self._now()
        payment_id = self.repo.create_payment(
            order_id=oid, direction=direction, amount=val, status=status,
            currency=currency or "RUB", method=method, paid_at=paid_at,
            comment=comment, legacy_ref=legacy_ref, actor_type=actor_type,
            actor_id=actor_id, actor_name=actor_name, channel=channel, now=now,
        )
        recalc = self.repo.recalc_order_paid(oid, now)
        return Result.success({"payment_id": payment_id, "recalc": recalc})

    def refund(self, *, order_id: Any, amount: Any, method: str = "refund",
               comment: str | None = None, actor_type: str = "system",
               actor_id: int | None = None, channel: str = "payments") -> Result[dict[str, Any]]:
        return self.add_payment(
            order_id=order_id, amount=amount, direction="out", status="completed",
            method=method, comment=comment or "Возврат клиенту",
            actor_type=actor_type, actor_id=actor_id, channel=channel,
        )

    def void(self, *, payment_id: Any, actor_type: str = "system",
             actor_id: int | None = None, channel: str = "payments") -> Result[dict[str, Any]]:
        pid = _to_int(payment_id)
        if pid is None or pid <= 0:
            return Result.failure(Error("payment_required", "Некорректный payment_id"))
        payment = self.repo.get_payment(pid)
        if not payment:
            return Result.failure(Error("payment_not_found", f"Платёж {pid} не найден"))
        now = self._now()
        ok = self.repo.void_payment(pid, now)
        if not ok:
            return Result.failure(Error("void_failed", "Не удалось аннулировать платёж"))
        recalc = self.repo.recalc_order_paid(int(payment["order_id"]), now)
        return Result.success({"payment_id": pid, "recalc": recalc})

    def recalc(self, *, order_id: Any) -> Result[dict[str, Any]]:
        oid = _to_int(order_id)
        if oid is None or oid <= 0:
            return Result.failure(Error("order_required", "Некорректный order_id"))
        res = self.repo.recalc_order_paid(oid, self._now())
        if res.get("ok"):
            return Result.success(res)
        return Result.failure(Error(res.get("error") or "recalc_failed",
                                    res.get("error") or "Не удалось пересчитать"))

    def migrate_legacy(self, *, dry_run: bool = False, actor_type: str = "system",
                       actor_id: int | None = None, channel: str = "payments") -> Result[dict[str, Any]]:
        res = self.repo.migrate_legacy_paid(
            dry_run=dry_run, actor_type=actor_type, actor_id=actor_id,
            channel=channel, now=self._now(),
        )
        if res.get("ok"):
            return Result.success(res)
        return Result.failure(Error("migrate_failed", "Перенос legacy paid завершился с ошибками",
                                    {"errors": res.get("errors")}))


def _to_int(value: Any) -> int | None:
    try:
        if value is None or value == "":
            return None
        return int(float(value))
    except (TypeError, ValueError):
        return None