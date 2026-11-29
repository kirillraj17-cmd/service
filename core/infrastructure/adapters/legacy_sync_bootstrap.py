from __future__ import annotations

"""
Legacy sync bootstrap.

Этот модуль безопасно подключает синхронизацию legacy bookings -> core_orders
без переписывания старых handler'ов и web API.

Принцип работы:
- импортирует модуль db.bookings;
- оборачивает ключевые функции-мутаторы;
- после успешного вызова оригинальной функции вызывает core sync hook;
- все ошибки синхронизации глотаются и логируются;
- оригинальное поведение старых функций не меняется.

Использование:

    from core.infrastructure.adapters.legacy_sync_bootstrap import install
    install()

Опционально можно задать контекст действия:

    from core.infrastructure.adapters.legacy_sync_bootstrap import actor_context

    with actor_context(actor_type="manager", actor_id=123, channel="bot"):
        bookings_repo.set_status(bid, "approved")

Если контекст не задан, используется:

    actor_type="system"
    actor_id=None
    channel="legacy_auto"
"""

import importlib
import logging
import threading
from typing import Any, Callable, Iterable

from core.infrastructure.adapters.core_sync_context import (
    sync_created,
    sync_master_assigned,
    sync_status,
    sync_updated,
)

logger = logging.getLogger(__name__)

# ============================================================================
# Actor context
# ============================================================================

_CONTEXT = threading.local()

_INSTALLED_MODULES: dict[str, set[str]] = {}

DEFAULT_ACTOR_TYPE = "system"
DEFAULT_ACTOR_ID: int | None = None
DEFAULT_CHANNEL = "legacy_auto"

STATUS_TO_ACTION: dict[str, str] = {
    "approved": "confirm",
    "in_progress": "start",
    "completed": "complete",
    "cancelled": "cancel",
}


def set_actor_context(
    actor_type: str = DEFAULT_ACTOR_TYPE,
    actor_id: int | None = DEFAULT_ACTOR_ID,
    channel: str = DEFAULT_CHANNEL,
) -> None:
    """
    Устанавливает контекст текущего потока для синхронизации.

    Можно использовать, если позже захочешь точно указывать,
    кто выполнил действие: manager / master / web / client.
    """
    _CONTEXT.actor_type = str(actor_type or DEFAULT_ACTOR_TYPE)
    _CONTEXT.actor_id = actor_id
    _CONTEXT.channel = str(channel or DEFAULT_CHANNEL)


def get_actor_context() -> dict[str, Any]:
    """
    Возвращает текущий контекст действия.
    """
    return {
        "actor_type": getattr(_CONTEXT, "actor_type", DEFAULT_ACTOR_TYPE),
        "actor_id": getattr(_CONTEXT, "actor_id", DEFAULT_ACTOR_ID),
        "channel": getattr(_CONTEXT, "channel", DEFAULT_CHANNEL),
    }


def clear_actor_context() -> None:
    """
    Очищает контекст текущего потока.
    """
    for attr in ("actor_type", "actor_id", "channel"):
        if hasattr(_CONTEXT, attr):
            delattr(_CONTEXT, attr)


class actor_context:
    """
    Context manager для установки actor context.

    Пример:

        with actor_context(actor_type="manager", actor_id=uid, channel="bot"):
            bookings_repo.set_status(bid, "approved")
    """

    def __init__(
        self,
        actor_type: str = DEFAULT_ACTOR_TYPE,
        actor_id: int | None = DEFAULT_ACTOR_ID,
        channel: str = DEFAULT_CHANNEL,
    ) -> None:
        self.actor_type = actor_type
        self.actor_id = actor_id
        self.channel = channel
        self._old: dict[str, Any] | None = None

    def __enter__(self) -> "actor_context":
        self._old = get_actor_context()
        set_actor_context(
            actor_type=self.actor_type,
            actor_id=self.actor_id,
            channel=self.channel,
        )
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._old is not None:
            set_actor_context(
                actor_type=self._old.get("actor_type", DEFAULT_ACTOR_TYPE),
                actor_id=self._old.get("actor_id"),
                channel=self._old.get("channel", DEFAULT_CHANNEL),
            )
        else:
            clear_actor_context()


# ============================================================================
# Small helpers
# ============================================================================


def _to_int(value: Any) -> int | None:
    try:
        if value is None:
            return None
        return int(value)
    except Exception:
        return None


def _to_lower_str(value: Any) -> str:
    try:
        return str(value or "").strip().lower()
    except Exception:
        return ""


def _safe_call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """
    Вызывает функцию, глотая любые исключения.

    Используется только для core sync, чтобы сбой синхронизации
    не мог сломать старый рабочий код.
    """
    try:
        return fn(*args, **kwargs)
    except Exception as e:
        logger.debug(f"[legacy_sync_bootstrap] safe call error in {getattr(fn, '__name__', fn)}: {e}")
        return None


def _get_named_arg(
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    names: Iterable[str],
    index: int | None = None,
) -> Any:
    """
    Достает аргумент по имени из kwargs или по позиции из args.
    """
    for name in names:
        if name in kwargs:
            return kwargs[name]

    if index is not None and len(args) > index:
        return args[index]

    return None


def _extract_id_from_result(result: Any) -> int | None:
    """
    Пытается достать booking_id из результата функции.

    Поддерживает:
    - int;
    - str digit;
    - dict с id/booking_id/bid;
    - tuple/list, где первый элемент содержит id;
    - объект с атрибутом id/booking_id.
    """
    if result is None:
        return None

    direct = _to_int(result)
    if direct is not None and direct > 0:
        return direct

    if isinstance(result, dict):
        for key in ("id", "booking_id", "bid", "order_id"):
            value = _to_int(result.get(key))
            if value is not None and value > 0:
                return value

    if isinstance(result, (tuple, list)):
        for item in result:
            value = _extract_id_from_result(item)
            if value is not None:
                return value

    for attr in ("id", "booking_id", "bid"):
        try:
            value = _to_int(getattr(result, attr, None))
            if value is not None and value > 0:
                return value
        except Exception:
            pass

    return None


def _mark_wrapped(wrapper: Callable[..., Any], original: Callable[..., Any]) -> Callable[..., Any]:
    try:
        wrapper.__name__ = getattr(original, "__name__", "core_sync_wrapper")
    except Exception:
        pass

    try:
        wrapper.__doc__ = getattr(original, "__doc__", None)
    except Exception:
        pass

    try:
        wrapper._core_sync_wrapped = True
    except Exception:
        pass

    try:
        wrapper._core_sync_original = original
    except Exception:
        pass

    return wrapper


# ============================================================================
# Wrappers
# ============================================================================


def _wrap_create(func: Callable[..., Any]) -> Callable[..., Any]:
    """
    Оборачивает create_booking / create_offline_booking.

    После успешного создания legacy booking синхронизирует его в core_order.
    """

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        result = func(*args, **kwargs)

        try:
            booking_id = _extract_id_from_result(result)
            if booking_id is not None:
                ctx = get_actor_context()
                _safe_call(sync_created, booking_id, **ctx)
        except Exception as e:
            logger.debug(f"[legacy_sync_bootstrap] create sync error: {e}")

        return result

    return _mark_wrapped(wrapper, func)


def _wrap_set_status(func: Callable[..., Any]) -> Callable[..., Any]:
    """
    Оборачивает set_status.

    Ожидается сигнатура вида:

        set_status(booking_id, status)

    или keyword-варианты:

        set_status(bid=..., status=...)
    """

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        booking_id = _get_named_arg(
            args,
            kwargs,
            ("bid", "booking_id", "order_id", "id"),
            index=0,
        )

        status = _get_named_arg(
            args,
            kwargs,
            ("status", "new_status", "value"),
            index=1,
        )

        result = func(*args, **kwargs)

        try:
            bid = _to_int(booking_id)
            action = STATUS_TO_ACTION.get(_to_lower_str(status))

            if bid is not None and action:
                ctx = get_actor_context()
                _safe_call(sync_status, bid, action, **ctx)
        except Exception as e:
            logger.debug(f"[legacy_sync_bootstrap] set_status sync error: {e}")

        return result

    return _mark_wrapped(wrapper, func)


def _wrap_complete(func: Callable[..., Any]) -> Callable[..., Any]:
    """
    Оборачивает complete_booking.

    Ожидается:

        complete_booking(booking_id)
    """

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        booking_id = _get_named_arg(
            args,
            kwargs,
            ("bid", "booking_id", "order_id", "id"),
            index=0,
        )

        result = func(*args, **kwargs)

        try:
            bid = _to_int(booking_id)
            if bid is not None:
                ctx = get_actor_context()
                _safe_call(sync_status, bid, "complete", **ctx)
        except Exception as e:
            logger.debug(f"[legacy_sync_bootstrap] complete sync error: {e}")

        return result

    return _mark_wrapped(wrapper, func)


def _wrap_update(func: Callable[..., Any]) -> Callable[..., Any]:
    """
    Оборачивает update_booking.

    После обновления синхронизирует ordinary fields.
    Если результат содержит master_changed=True, дополнительно
    синхронизирует назначение мастера.
    """

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        booking_id = _get_named_arg(
            args,
            kwargs,
            ("bid", "booking_id", "order_id", "id"),
            index=0,
        )

        result = func(*args, **kwargs)

        try:
            bid = _to_int(booking_id)
            if bid is not None:
                ctx = get_actor_context()
                _safe_call(sync_updated, bid, **ctx)

                if isinstance(result, dict) and result.get("master_changed"):
                    _safe_call(sync_master_assigned, bid, **ctx)
        except Exception as e:
            logger.debug(f"[legacy_sync_bootstrap] update sync error: {e}")

        return result

    return _mark_wrapped(wrapper, func)


def _wrap_set_master(func: Callable[..., Any]) -> Callable[..., Any]:
    """
    Оборачивает set_master, если такая функция существует.

    Ожидается:

        set_master(booking_id, master_id, ...)
    """

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        booking_id = _get_named_arg(
            args,
            kwargs,
            ("bid", "booking_id", "order_id", "id"),
            index=0,
        )

        result = func(*args, **kwargs)

        try:
            bid = _to_int(booking_id)
            if bid is not None:
                ctx = get_actor_context()
                _safe_call(sync_master_assigned, bid, **ctx)
        except Exception as e:
            logger.debug(f"[legacy_sync_bootstrap] set_master sync error: {e}")

        return result

    return _mark_wrapped(wrapper, func)


WRAPPERS: dict[str, Callable[[Callable[..., Any]], Callable[..., Any]]] = {
    "create_booking": _wrap_create,
    "create_offline_booking": _wrap_create,
    "set_status": _wrap_set_status,
    "complete_booking": _wrap_complete,
    "update_booking": _wrap_update,
    "set_master": _wrap_set_master,
}


# ============================================================================
# Install API
# ============================================================================


def install(module_path: str = "db.bookings") -> bool:
    """
    Устанавливает sync-обёртки в указанный модуль.

    По умолчанию:

        db.bookings

    Возвращает True, если хотя бы одна обёртка установлена.
    Функция идемпотентна: повторный вызов не двойнирует обёртки.
    """
    try:
        module = importlib.import_module(module_path)
    except Exception as e:
        logger.warning(f"[legacy_sync_bootstrap] не удалось импортировать {module_path}: {e}")
        return False

    installed_names = _INSTALLED_MODULES.setdefault(module_path, set())
    any_installed = False

    for name, make_wrapper in WRAPPERS.items():
        if name in installed_names:
            continue

        original = getattr(module, name, None)
        if not callable(original):
            continue

        if getattr(original, "_core_sync_wrapped", False):
            installed_names.add(name)
            continue

        try:
            wrapped = make_wrapper(original)
            setattr(module, name, wrapped)
            installed_names.add(name)
            any_installed = True
            logger.info(f"[legacy_sync_bootstrap] обёртка установлена: {module_path}.{name}")
        except Exception as e:
            logger.warning(
                f"[legacy_sync_bootstrap] не удалось обернуть {module_path}.{name}: {e}"
            )

    return any_installed


def install_many(module_paths: Iterable[str] = ("db.bookings",)) -> dict[str, bool]:
    """
    Устанавливает обёртки в несколько модулей.

    Возвращает словарь:

        {
            "db.bookings": True,
            ...
        }
    """
    result: dict[str, bool] = {}

    for path in module_paths:
        result[path] = install(path)

    return result


def is_installed(module_path: str = "db.bookings", func_name: str | None = None) -> bool:
    """
    Проверяет, установлены ли обёртки.

    Если func_name не указан — проверяет любой установленный функтор в модуле.
    """
    installed = _INSTALLED_MODULES.get(module_path)

    if not installed:
        return False

    if func_name is None:
        return True

    return func_name in installed


def reset_install_state() -> None:
    """
    Сбрасывает служебное состояние установки.

    Используется в тестах.
    Не снимает уже установленные обёртки с модулей.
    """
    _INSTALLED_MODULES.clear()