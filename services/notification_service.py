"""Сервис уведомлений."""
import logging
from api import max_api as api
from db import clients as clients_repo
from db import managers as managers_repo

logger = logging.getLogger(__name__)


async def send(chat_id: int | None, text: str, rows=None, fmt: str = "markdown") -> bool:
    """Отправка сообщения в чат. Базовая функция."""
    if chat_id is None:
        logger.error("send: chat_id is None")
        return False
    return await api.send_message(chat_id, text, rows, fmt)


async def notify(user_id: int, text: str, rows=None) -> bool:
    """Отправляет сообщение пользователю по его user_id."""
    if not user_id:
        return False
    chat_id = clients_repo.get_chat_id(user_id)
    if not chat_id:
        logger.warning(f"notify: нет chat_id для user_id={user_id}")
        return False
    return await send(chat_id, text, rows)


async def notify_managers(text: str, rows=None, exclude_user_id: int | None = None):
    """Отправляет сообщение всем менеджерам (кроме опционально указанного)."""
    manager_ids = managers_repo.manager_ids()
    chat_ids = {}
    for mid in manager_ids:
        if exclude_user_id and mid == exclude_user_id:
            continue
        chat_ids[mid] = clients_repo.get_chat_id(mid)
    for mid, cid in chat_ids.items():
        if cid is None:
            logger.warning(f"notify_managers: нет chat_id для менеджера {mid}")
            continue
        try:
            await send(cid, text, rows)
        except Exception as e:
            logger.error(f"notify_managers: ошибка отправки менеджеру {mid}: {e}")


async def notify_owner(text: str, rows=None):
    """Отправляет сообщение владельцу."""
    from config import OWNER_ID
    try:
        await notify(OWNER_ID, text, rows)
    except Exception as e:
        logger.error(f"notify_owner: ошибка: {e}")


async def notify_all_staff(text: str, rows=None, exclude_user_id: int | None = None):
    """Уведомляет ВСЕХ: менеджеров + владельца.

    Исключает отправителя (exclude_user_id), чтобы он не получал
    уведомление о своём же действии.
    """
    from config import OWNER_ID

    seen = set()
    if exclude_user_id:
        seen.add(exclude_user_id)

    chat_map = {}
    for mid in managers_repo.manager_ids():
        if mid in seen:
            continue
        chat_map[mid] = clients_repo.get_chat_id(mid)
        seen.add(mid)

    if OWNER_ID not in seen:
        chat_map[OWNER_ID] = clients_repo.get_chat_id(OWNER_ID)

    for uid, cid in chat_map.items():
        if cid is None:
            continue
        try:
            await send(cid, text, rows)
        except Exception as e:
            logger.error(f"notify_all_staff: ошибка пользователю {uid}: {e}")


def btn_open_booking(bid: int):
    """Кнопка «Открыть запись #N»."""
    return [[api.button(f"📋 Открыть запись #{bid}", f"bk:view:{bid}")]]
