from __future__ import annotations

from datetime import datetime
from typing import Any

from core.domain.common import Error, Result
from core.domain.stock import normalize_article
from core.infrastructure.adapters.system_clock import SystemClock
from core.infrastructure.repositories.sqlite_stock_repository import (
    SqliteStockRepository,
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


class StockService:
    """
    Прикладной сервис складского ядра.

    Отвечает за:
    - валидацию входных данных;
    - выбор склада по умолчанию;
    - вызов репозитория;
    - преобразование результата репозитория в Result.
    """

    def __init__(
        self,
        repository: SqliteStockRepository | None = None,
        clock: SystemClock | None = None,
    ) -> None:
        self.repo = repository or SqliteStockRepository()
        self.clock = clock or SystemClock()

    # ------------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------------

    def _now(self) -> datetime:
        return self.clock.now()

    def _warehouse_id(self, warehouse_id: int | None = None) -> int:
        if warehouse_id is not None:
            return int(warehouse_id)
        return self.repo.ensure_default_warehouse()

    @staticmethod
    def _repo_result_to_result(
        res: dict[str, Any],
        default_message: str = "Складская операция не выполнена",
    ) -> Result[dict[str, Any]]:
        if res.get("ok"):
            value = res.get("balance") or res
            return Result.success(value)

        error_code = str(res.get("error") or "stock_error")
        message = str(res.get("message") or default_message)

        details = {
            key: value
            for key, value in res.items()
            if key not in {"ok", "error", "message", "balance"}
        }

        return Result.failure(Error(error_code, message, details))

    @staticmethod
    def _validate_article(article: Any) -> tuple[str, Error | None]:
        normalized = normalize_article(article)
        if not normalized:
            return "", Error("article_required", "Артикул не задан")
        return normalized, None

    @staticmethod
    def _validate_positive_qty(quantity: Any) -> tuple[float, Error | None]:
        try:
            qty = float(quantity)
        except (TypeError, ValueError):
            return 0.0, Error("invalid_quantity", "Количество должно быть числом")

        if qty <= 0:
            return 0.0, Error("invalid_quantity", "Количество должно быть больше нуля")

        return qty, None

    @staticmethod
    def _validate_non_negative_qty(quantity: Any) -> tuple[float, Error | None]:
        try:
            qty = float(quantity)
        except (TypeError, ValueError):
            return 0.0, Error("invalid_quantity", "Количество должно быть числом")

        if qty < 0:
            return 0.0, Error("invalid_quantity", "Количество не может быть отрицательным")

        return qty, None

    # ------------------------------------------------------------------------
    # Warehouse / queries
    # ------------------------------------------------------------------------

    def ensure_default_warehouse(self) -> int:
        return self.repo.ensure_default_warehouse()

    def status(self) -> dict[str, Any]:
        counts = self.repo.status_counts()
        counts["default_warehouse_id"] = self.repo.ensure_default_warehouse()
        return counts

    def get_balance(
        self,
        article: Any,
        warehouse_id: int | None = None,
    ) -> dict[str, Any] | None:
        art, err = self._validate_article(article)
        if err:
            return None

        wh = self._warehouse_id(warehouse_id)
        return self.repo.get_balance(wh, art)

    def list_balances(
        self,
        *,
        warehouse_id: int | None = None,
        search: str | None = None,
        low_stock: bool = False,
        threshold: float | None = None,
        page: int = 1,
        per_page: int = 50,
    ) -> dict[str, Any]:
        wh = self._warehouse_id(warehouse_id) if warehouse_id is not None else None

        effective_threshold = threshold
        if low_stock:
            effective_threshold = 0.0 if threshold is None else threshold

        return self.repo.list_balances(
            warehouse_id=wh,
            search=search,
            threshold=effective_threshold,
            page=page,
            per_page=per_page,
        )

    def list_movements(
        self,
        *,
        warehouse_id: int | None = None,
        article: str | None = None,
        order_id: int | None = None,
        movement_type: str | None = None,
        page: int = 1,
        per_page: int = 50,
    ) -> dict[str, Any]:
        wh = self._warehouse_id(warehouse_id) if warehouse_id is not None else None

        return self.repo.list_movements(
            warehouse_id=wh,
            article=article,
            order_id=order_id,
            movement_type=movement_type,
            page=page,
            per_page=per_page,
        )

    def rebuild_balances(self) -> Result[dict[str, Any]]:
        try:
            now = self._now()
            count = self.repo.rebuild_balances(now)
            return Result.success({"rebuilt": count, "at": now.isoformat()})
        except Exception as e:
            return Result.failure(Error("storage_error", str(e)))

    # ------------------------------------------------------------------------
    # Legacy import
    # ------------------------------------------------------------------------

    def import_legacy_parts(
        self,
        *,
        mode: str = "if_missing",
        dry_run: bool = False,
        limit: int | None = None,
        only_used: bool = False,
        include_zero: bool = True,
        min_stock: float = 0.0,
        batch_size: int = 500,
        actor_type: str = "system",
        actor_id: int | None = None,
    ) -> Result[dict[str, Any]]:
        """
        Импорт/синхронизация остатков из старой таблицы parts.

        Режимы:
        - if_missing: создаёт initial движение только если по артикулу ещё нет движений;
        - sync: приводит текущий остаток к значению stock из старой таблицы parts
                через inventory_gain / inventory_loss.

        Важные флаги:
        - only_used=True: читать только артикулы, которые есть в core_order_parts;
        - include_zero=False: пропускать запчасти с stock=0 / NULL;
        - min_stock>0: читать только stock >= min_stock;
        - dry_run=True: ничего не записывать.

        CLI по умолчанию использует include_zero=False,
        чтобы не создавать десятки тысяч нулевых балансов.
        """
        if not self.repo.legacy_parts_table_exists():
            return Result.failure(
                Error("legacy_table_missing", "Таблица parts не найдена")
            )

        mode = str(mode or "if_missing").strip().lower()
        if mode not in {"if_missing", "sync"}:
            return Result.failure(
                Error("invalid_mode", "Режим должен быть if_missing или sync")
            )

        batch_size = max(1, int(batch_size or 500))
        min_stock = max(0.0, _to_float(min_stock, 0.0))

        wh = self.repo.ensure_default_warehouse()

        used_articles: list[str] | None = None
        if only_used:
            used_articles = self.repo.list_used_articles_from_core_orders(limit=None)
            if not used_articles:
                return Result.success(
                    {
                        "ok": True,
                        "mode": mode,
                        "dry_run": dry_run,
                        "warehouse_id": wh,
                        "only_used": True,
                        "include_zero": include_zero,
                        "min_stock": min_stock,
                        "read_rows": 0,
                        "processed": 0,
                        "message": "Нет core_order_parts с заполненным article.",
                        "errors": [],
                        "actions": [],
                    }
                )

        rows = self.repo.fetch_legacy_parts(
            limit=limit,
            include_zero=include_zero,
            min_stock=min_stock,
            articles=used_articles,
        )

        summary: dict[str, Any] = {
            "ok": True,
            "mode": mode,
            "dry_run": dry_run,
            "warehouse_id": wh,
            "only_used": bool(only_used),
            "include_zero": bool(include_zero),
            "min_stock": min_stock,
            "batch_size": batch_size,
            "read_rows": len(rows),
            "processed": 0,
            "planned_initial": 0,
            "created_initial": 0,
            "planned_adjusted": 0,
            "adjusted": 0,
            "planned_zero": 0,
            "zeroens": 0,
            "skipped_existing": 0,
            "skipped_zero": 0,
            "skipped_equal": 0,
            "skipped_invalid": 0,
            "failed": 0,
            "errors": [],
            "actions": [],
        }

        if not rows:
            return Result.success(summary)

        def add_action(action: dict[str, Any]) -> None:
            if len(summary["actions"]) < 200:
                summary["actions"].append(action)

        def add_error(error: dict[str, Any]) -> None:
            if len(summary["errors"]) < 50:
                summary["errors"].append(error)

        article_list = [normalize_article(row.get("article")) for row in rows]
        moved_articles = self.repo.articles_with_movements(wh, article_list)

        current_map: dict[str, float] = {}
        if mode == "sync":
            current_map = self.repo.bulk_get_on_hand(wh, article_list)

        now = self._now()
        zero_rows_to_ensure: list[tuple[str, str | None]] = []

        for row in rows:
            summary["processed"] += 1

            article = normalize_article(row.get("article"))
            name = str(row.get("name") or "").strip() or None
            stock = max(0.0, _to_float(row.get("stock"), 0.0))
            cost = max(0.0, _to_float(row.get("cost"), 0.0))
            price = max(0.0, _to_float(row.get("price"), 0.0))

            action: dict[str, Any] = {
                "article": article,
                "name": name,
                "legacy_stock": stock,
            }

            if not article:
                summary["skipped_invalid"] += 1
                action["result"] = "skip_invalid_article"
                add_action(action)
                continue

            if stock <= EPS and not include_zero:
                summary["skipped_zero"] += 1
                action["result"] = "skip_zero_stock"
                add_action(action)
                continue

            has_movements = article in moved_articles
            action["has_movements"] = has_movements

            try:
                if mode == "if_missing":
                    if has_movements:
                        summary["skipped_existing"] += 1
                        action["result"] = "skip_existing"
                        add_action(action)
                        continue

                    if stock > EPS:
                        action["result"] = "initial"
                        action["quantity"] = stock

                        if dry_run:
                            summary["planned_initial"] += 1
                        else:
                            res = self.repo.initial_stock(
                                warehouse_id=wh,
                                article=article,
                                part_name=name,
                                quantity=stock,
                                unit_cost=cost,
                                unit_price=price,
                                now=now,
                                actor_type=actor_type,
                                actor_id=actor_id,
                                reason="legacy_import_if_missing",
                                comment="Импорт остатка из legacy parts",
                            )

                            if res.get("ok"):
                                summary["created_initial"] += 1
                            else:
                                summary["failed"] += 1
                                action["result"] = "error"
                                action["error"] = res.get("error")
                                add_error({
                                    "article": article,
                                    "error": res.get("error"),
                                    "message": res.get("message"),
                                })
                    else:
                        action["result"] = "zero_balance"

                        if dry_run:
                            summary["planned_zero"] += 1
                        else:
                            zero_rows_to_ensure.append((article, name))

                    add_action(action)
                    continue

                # mode == sync
                current = _to_float(current_map.get(article), 0.0)
                diff = stock - current

                action["current_stock"] = current
                action["diff"] = diff

                if abs(diff) <= EPS:
                    summary["skipped_equal"] += 1
                    action["result"] = "skip_equal"
                    add_action(action)
                    continue

                if not has_movements and stock > EPS:
                    action["result"] = "initial"
                    action["quantity"] = stock

                    if dry_run:
                        summary["planned_initial"] += 1
                    else:
                        res = self.repo.initial_stock(
                            warehouse_id=wh,
                            article=article,
                            part_name=name,
                            quantity=stock,
                            unit_cost=cost,
                            unit_price=price,
                            now=now,
                            actor_type=actor_type,
                            actor_id=actor_id,
                            reason="legacy_import_sync_initial",
                            comment="Первичная синхронизация остатка из legacy parts",
                        )

                        if res.get("ok"):
                            summary["created_initial"] += 1
                        else:
                            summary["failed"] += 1
                            action["result"] = "error"
                            action["error"] = res.get("error")
                            add_error({
                                "article": article,
                                "error": res.get("error"),
                                "message": res.get("message"),
                            })
                else:
                    action["result"] = "inventory_adjust"

                    if dry_run:
                        summary["planned_adjusted"] += 1
                    else:
                        res = self.repo.inventory_set_stock(
                            warehouse_id=wh,
                            article=article,
                            part_name=name,
                            counted_quantity=stock,
                            unit_cost=cost,
                            unit_price=price,
                            now=now,
                            actor_type=actor_type,
                            actor_id=actor_id,
                            reason="legacy_import_sync",
                            comment="Синхронизация остатка из legacy parts",
                        )

                        if res.get("ok"):
                            summary["adjusted"] += 1
                        else:
                            summary["failed"] += 1
                            action["result"] = "error"
                            action["error"] = res.get("error")
                            add_error({
                                "article": article,
                                "error": res.get("error"),
                                "message": res.get("message"),
                            })

                add_action(action)

            except Exception as e:
                summary["failed"] += 1
                action["result"] = "exception"
                action["error"] = str(e)
                add_error({
                    "article": article,
                    "error": "exception",
                    "message": str(e),
                })
                add_action(action)

        if not dry_run and zero_rows_to_ensure:
            try:
                ensured = self.repo.bulk_ensure_balances(wh, zero_rows_to_ensure, now)
                summary["zeroens"] = ensured
            except Exception as e:
                summary["failed"] += len(zero_rows_to_ensure)
                add_error({
                    "scope": "bulk_ensure_balances",
                    "error": "exception",
                    "message": str(e),
                    "count": len(zero_rows_to_ensure),
                })

        summary["ok"] = summary["failed"] == 0

        if summary["ok"]:
            return Result.success(summary)

        return Result.failure(
            Error(
                "import_failed",
                "Импорт legacy parts завершился с ошибками",
                {
                    "failed": summary["failed"],
                    "errors": summary["errors"],
                },
            )
        )

    # ------------------------------------------------------------------------
    # Mutations
    # ------------------------------------------------------------------------

    def initial_stock(
        self,
        *,
        article: Any,
        quantity: Any,
        part_name: str | None = None,
        unit_cost: Any = 0.0,
        unit_price: Any = 0.0,
        warehouse_id: int | None = None,
        actor_type: str = "system",
        actor_id: int | None = None,
        reason: str | None = None,
        comment: str | None = None,
    ) -> Result[dict[str, Any]]:
        art, err = self._validate_article(article)
        if err:
            return Result.failure(err)

        qty, err = self._validate_non_negative_qty(quantity)
        if err:
            return Result.failure(err)

        wh = self._warehouse_id(warehouse_id)

        res = self.repo.initial_stock(
            warehouse_id=wh,
            article=art,
            part_name=part_name,
            quantity=qty,
            unit_cost=_to_float(unit_cost),
            unit_price=_to_float(unit_price),
            now=self._now(),
            actor_type=actor_type,
            actor_id=actor_id,
            reason=reason,
            comment=comment,
        )

        return self._repo_result_to_result(res, "Не удалось создать начальный остаток")

    def receive(
        self,
        *,
        article: Any,
        quantity: Any,
        part_name: str | None = None,
        unit_cost: Any = 0.0,
        unit_price: Any = 0.0,
        supplier_id: Any = None,
        purchase_id: Any = None,
        warehouse_id: int | None = None,
        actor_type: str = "system",
        actor_id: int | None = None,
        reason: str | None = None,
        comment: str | None = None,
    ) -> Result[dict[str, Any]]:
        art, err = self._validate_article(article)
        if err:
            return Result.failure(err)

        qty, err = self._validate_positive_qty(quantity)
        if err:
            return Result.failure(err)

        wh = self._warehouse_id(warehouse_id)

        res = self.repo.receive_stock(
            warehouse_id=wh,
            article=art,
            part_name=part_name,
            quantity=qty,
            unit_cost=_to_float(unit_cost),
            unit_price=_to_float(unit_price),
            supplier_id=_to_int(supplier_id),
            purchase_id=_to_int(purchase_id),
            now=self._now(),
            actor_type=actor_type,
            actor_id=actor_id,
            reason=reason,
            comment=comment,
        )

        return self._repo_result_to_result(res, "Не удалось оприходовать запчасть")

    def reserve(
        self,
        *,
        order_id: Any,
        article: Any,
        quantity: Any,
        part_name: str | None = None,
        unit_cost: Any = 0.0,
        unit_price: Any = 0.0,
        warehouse_id: int | None = None,
        actor_type: str = "system",
        actor_id: int | None = None,
        comment: str | None = None,
    ) -> Result[dict[str, Any]]:
        art, err = self._validate_article(article)
        if err:
            return Result.failure(err)

        qty, err = self._validate_positive_qty(quantity)
        if err:
            return Result.failure(err)

        oid = _to_int(order_id)
        if oid is None or oid <= 0:
            return Result.failure(Error("order_required", "Некорректный order_id"))

        wh = self._warehouse_id(warehouse_id)

        res = self.repo.reserve_stock(
            warehouse_id=wh,
            order_id=oid,
            article=art,
            part_name=part_name,
            quantity=qty,
            unit_cost=_to_float(unit_cost),
            unit_price=_to_float(unit_price),
            now=self._now(),
            actor_type=actor_type,
            actor_id=actor_id,
            comment=comment,
        )

        return self._repo_result_to_result(res, "Не удалось зарезервировать запчасть")

    def unreserve(
        self,
        *,
        order_id: Any,
        article: Any,
        quantity: Any,
        warehouse_id: int | None = None,
        actor_type: str = "system",
        actor_id: int | None = None,
        comment: str | None = None,
    ) -> Result[dict[str, Any]]:
        art, err = self._validate_article(article)
        if err:
            return Result.failure(err)

        qty, err = self._validate_positive_qty(quantity)
        if err:
            return Result.failure(err)

        oid = _to_int(order_id)
        if oid is None or oid <= 0:
            return Result.failure(Error("order_required", "Некорректный order_id"))

        wh = self._warehouse_id(warehouse_id)

        res = self.repo.unreserve_stock(
            warehouse_id=wh,
            order_id=oid,
            article=art,
            quantity=qty,
            now=self._now(),
            actor_type=actor_type,
            actor_id=actor_id,
            comment=comment,
        )

        return self._repo_result_to_result(res, "Не удалось снять резерв")

    def consume(
        self,
        *,
        article: Any,
        quantity: Any,
        order_id: Any = None,
        part_name: str | None = None,
        unit_cost: Any = 0.0,
        unit_price: Any = 0.0,
        warehouse_id: int | None = None,
        actor_type: str = "system",
        actor_id: int | None = None,
        comment: str | None = None,
    ) -> Result[dict[str, Any]]:
        art, err = self._validate_article(article)
        if err:
            return Result.failure(err)

        qty, err = self._validate_positive_qty(quantity)
        if err:
            return Result.failure(err)

        oid = _to_int(order_id)
        wh = self._warehouse_id(warehouse_id)

        res = self.repo.consume_stock(
            warehouse_id=wh,
            order_id=oid,
            article=art,
            part_name=part_name,
            quantity=qty,
            unit_cost=_to_float(unit_cost),
            unit_price=_to_float(unit_price),
            now=self._now(),
            actor_type=actor_type,
            actor_id=actor_id,
            comment=comment,
        )

        return self._repo_result_to_result(res, "Не удалось списать запчасть")

    def return_from_client(
        self,
        *,
        article: Any,
        quantity: Any,
        order_id: Any = None,
        part_name: str | None = None,
        unit_cost: Any = 0.0,
        unit_price: Any = 0.0,
        warehouse_id: int | None = None,
        actor_type: str = "system",
        actor_id: int | None = None,
        comment: str | None = None,
    ) -> Result[dict[str, Any]]:
        art, err = self._validate_article(article)
        if err:
            return Result.failure(err)

        qty, err = self._validate_positive_qty(quantity)
        if err:
            return Result.failure(err)

        oid = _to_int(order_id)
        wh = self._warehouse_id(warehouse_id)

        res = self.repo.return_from_client_stock(
            warehouse_id=wh,
            order_id=oid,
            article=art,
            part_name=part_name,
            quantity=qty,
            unit_cost=_to_float(unit_cost),
            unit_price=_to_float(unit_price),
            now=self._now(),
            actor_type=actor_type,
            actor_id=actor_id,
            comment=comment,
        )

        return self._repo_result_to_result(res, "Не удалось принять возврат от клиента")

    def return_to_supplier(
        self,
        *,
        article: Any,
        quantity: Any,
        part_name: str | None = None,
        unit_cost: Any = 0.0,
        unit_price: Any = 0.0,
        supplier_id: Any = None,
        warehouse_id: int | None = None,
        actor_type: str = "system",
        actor_id: int | None = None,
        reason: str | None = None,
        comment: str | None = None,
    ) -> Result[dict[str, Any]]:
        art, err = self._validate_article(article)
        if err:
            return Result.failure(err)

        qty, err = self._validate_positive_qty(quantity)
        if err:
            return Result.failure(err)

        wh = self._warehouse_id(warehouse_id)

        res = self.repo.return_to_supplier_stock(
            warehouse_id=wh,
            article=art,
            part_name=part_name,
            quantity=qty,
            unit_cost=_to_float(unit_cost),
            unit_price=_to_float(unit_price),
            supplier_id=_to_int(supplier_id),
            now=self._now(),
            actor_type=actor_type,
            actor_id=actor_id,
            reason=reason,
            comment=comment,
        )

        return self._repo_result_to_result(res, "Не удалось оформить возврат поставщику")

    def write_off(
        self,
        *,
        article: Any,
        quantity: Any,
        part_name: str | None = None,
        unit_cost: Any = 0.0,
        unit_price: Any = 0.0,
        warehouse_id: int | None = None,
        actor_type: str = "system",
        actor_id: int | None = None,
        reason: str | None = None,
        comment: str | None = None,
    ) -> Result[dict[str, Any]]:
        art, err = self._validate_article(article)
        if err:
            return Result.failure(err)

        qty, err = self._validate_positive_qty(quantity)
        if err:
            return Result.failure(err)

        wh = self._warehouse_id(warehouse_id)

        res = self.repo.write_off_stock(
            warehouse_id=wh,
            article=art,
            part_name=part_name,
            quantity=qty,
            unit_cost=_to_float(unit_cost),
            unit_price=_to_float(unit_price),
            now=self._now(),
            actor_type=actor_type,
            actor_id=actor_id,
            reason=reason,
            comment=comment,
        )

        return self._repo_result_to_result(res, "Не удалось списать запчасть")

    def inventory_set(
        self,
        *,
        article: Any,
        counted_quantity: Any,
        part_name: str | None = None,
        unit_cost: Any = 0.0,
        unit_price: Any = 0.0,
        warehouse_id: int | None = None,
        actor_type: str = "system",
        actor_id: int | None = None,
        reason: str | None = None,
        comment: str | None = None,
    ) -> Result[dict[str, Any]]:
        art, err = self._validate_article(article)
        if err:
            return Result.failure(err)

        qty, err = self._validate_non_negative_qty(counted_quantity)
        if err:
            return Result.failure(err)

        wh = self._warehouse_id(warehouse_id)

        res = self.repo.inventory_set_stock(
            warehouse_id=wh,
            article=art,
            part_name=part_name,
            counted_quantity=qty,
            unit_cost=_to_float(unit_cost),
            unit_price=_to_float(unit_price),
            now=self._now(),
            actor_type=actor_type,
            actor_id=actor_id,
            reason=reason,
            comment=comment,
        )

        return self._repo_result_to_result(res, "Не выполнить инвентаризацию")