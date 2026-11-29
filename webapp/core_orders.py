"""Core-заказы: список, карточка, действия."""
from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from core.application.commands import CancelOrderCommand, CompleteOrderCommand, ConfirmOrderCommand, StartOrderCommand
from core.application.queries.core_order_queries import CoreOrderQueries
from core.application.services.order_service import OrderService
from core.application.services.order_stock_integration_service import OrderStockIntegrationService
from core.application.services.payment_service import PaymentService
from core.application.services.work_part_normalization_service import WorkPartNormalizationService
from core.infrastructure.adapters.system_clock import SystemClock
from core.infrastructure.repositories.sqlite_core_order_read_repository import SqliteCoreOrderReadRepository
from core.infrastructure.repositories.sqlite_order_repository import SqliteOrderRepository
from core.infrastructure.repositories.sqlite_payments_repository import SqlitePaymentsRepository
from webapp import auth

router = APIRouter(prefix="/core-orders", tags=["core-orders"])

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _queries() -> CoreOrderQueries:
    return CoreOrderQueries(SqliteCoreOrderReadRepository())


def _clean_link(**params: Any) -> str:
    clean: dict[str, str] = {}
    for key, value in params.items():
        if value is None:
            continue
        text = str(value).strip()
        if not text:
            continue
        if key == "page" and text == "1":
            continue
        clean[key] = text
    if not clean:
        return "/core-orders"
    return "/core-orders?" + urlencode(clean)


@router.get("", response_class=HTMLResponse)
async def core_orders_list(
    request: Request,
    status: str | None = Query(None),
    search: str | None = Query(None),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    page: int = Query(1, ge=1),
):
    user, redir = auth.check_access(request, ["owner", "manager"])
    if redir:
        return redir

    qs = _queries()
    data = qs.list_orders(
        status=status,
        search=search,
        date_from=date_from,
        date_to=date_to,
        page=page,
        per_page=25,
    )
    counts = qs.status_counts()

    prev_link = None
    next_link = None
    if data["page"] > 1:
        prev_link = _clean_link(
            status=status, search=search,
            date_from=date_from, date_to=date_to,
            page=data["page"] - 1,
        )
    if data["page"] < data["pages"]:
        next_link = _clean_link(
            status=status, search=search,
            date_from=date_from, date_to=date_to,
            page=data["page"] + 1,
        )

    reset_link = _clean_link()

    return templates.TemplateResponse(
        request=request,
        name="core_orders.html",
        context={
            "user": user,
            "items": data["items"],
            "total": data["total"],
            "page": data["page"],
            "pages": data["pages"],
            "per_page": data["per_page"],
            "status": status or "",
            "search": search or "",
            "date_from": date_from or "",
            "date_to": date_to or "",
            "status_counts": counts,
            "prev_link": prev_link,
            "next_link": next_link,
            "reset_link": reset_link,
        },
    )


@router.get("/{order_id}", response_class=HTMLResponse)
async def core_order_detail(request: Request, order_id: int):
    user, redir = auth.check_access(request, ["owner", "manager"])
    if redir:
        return redir

    order = _queries().get_order_detail(order_id)
    if not order:
        return HTMLResponse(
            "<div class='empty-state'><p>Core-заказ не найден</p><p><a href='/core-orders' class='btn-secondary'>К списку</a></p></div>",
            status_code=404,
        )

    return templates.TemplateResponse(
        request=request,
        name="core_order_detail.html",
        context={
            "user": user,
            "order": order,
        },
    )


@router.post("/{order_id}/action/{action}")
async def core_order_action(request: Request, order_id: int, action: str):
    user, redir = auth.check_access(request, ["owner", "manager"])
    if redir:
        return redir

    referer = request.headers.get("referer") or ""
    host = request.headers.get("host") or ""
    if host and host not in referer:
        return RedirectResponse(url="/core-orders?error=csrf", status_code=302)

    order_service = OrderService(SqliteOrderRepository(), SystemClock())
    actor_type = "web"
    actor_id = user["id"]
    channel = "webapp"

    result = None
    if action == "confirm":
        result = order_service.confirm(ConfirmOrderCommand(order_id=order_id, actor_type=actor_type, actor_id=actor_id, channel=channel))
    elif action == "start":
        result = order_service.start(StartOrderCommand(order_id=order_id, actor_type=actor_type, actor_id=actor_id, channel=channel))
    elif action == "complete":
        result = order_service.complete(CompleteOrderCommand(order_id=order_id, actor_type=actor_type, actor_id=actor_id, channel=channel))
    elif action == "cancel":
        result = order_service.cancel(CancelOrderCommand(order_id=order_id, actor_type=actor_type, actor_id=actor_id, channel=channel))
    elif action == "normalize":
        norm = WorkPartNormalizationService()
        norm.normalize_order(order_id, force=True, recalc=True)
        return RedirectResponse(url=f"/core-orders/{order_id}?success=normalized", status_code=302)
    elif action == "sync_stock":
        stock = OrderStockIntegrationService()
        stock.sync_order(order_id=order_id, dry_run=False, actor_type=actor_type, actor_id=actor_id, channel=channel)
        return RedirectResponse(url=f"/core-orders/{order_id}?success=stock_synced", status_code=302)
    else:
        return RedirectResponse(url=f"/core-orders/{order_id}?error=unknown_action", status_code=302)

    if result and result.ok:
        return RedirectResponse(url=f"/core-orders/{order_id}?success={action}", status_code=302)
    else:
        err = result.error.code if result and result.error else "failed"
        return RedirectResponse(url=f"/core-orders/{order_id}?error={err}", status_code=302)


@router.post("/{order_id}/payment")
async def core_order_add_payment(request: Request, order_id: int):
    user, redir = auth.check_access(request, ["owner", "manager"])
    if redir:
        return redir

    form = await request.form()
    amount_raw = (form.get("amount") or "").strip()
    method = (form.get("method") or "cash").strip()
    comment = (form.get("comment") or "").strip() or None

    if not amount_raw.replace(".", "").isdigit():
        return RedirectResponse(url=f"/core-orders/{order_id}?error=invalid_amount", status_code=302)

    amount = float(amount_raw)
    if amount <= 0:
        return RedirectResponse(url=f"/core-orders/{order_id}?error=invalid_amount", status_code=302)

    ps = PaymentService(SqlitePaymentsRepository(), SystemClock())
    res = ps.add_payment(
        order_id=order_id,
        amount=amount,
        direction="in",
        status="completed",
        method=method,
        comment=comment,
        actor_type="web",
        actor_id=user["id"],
        channel="webapp",
    )
    if res.ok:
        return RedirectResponse(url=f"/core-orders/{order_id}?success=payment_added", status_code=302)
    else:
        err = res.error.code if res.error else "payment_failed"
        return RedirectResponse(url=f"/core-orders/{order_id}?error={err}", status_code=302)