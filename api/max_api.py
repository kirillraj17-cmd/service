"""Прямой клиент MAX Bot API через aiohttp."""
import asyncio
import logging
import ssl
from typing import Any
import aiohttp
import config

logger = logging.getLogger(__name__)

BASE = config.BASE_URL.rstrip("/")
_session: aiohttp.ClientSession | None = None
_ssl_ctx: ssl.SSLContext | None = None

MAX_RETRIES = 3
RETRY_BACKOFF = 1.0


def _make_ssl() -> ssl.SSLContext:
    global _ssl_ctx
    if _ssl_ctx is not None:
        return _ssl_ctx
    ctx = ssl.create_default_context()
    if hasattr(config, 'SSL_CERT_PATH') and config.SSL_CERT_PATH:
        try:
            ctx.load_verify_locations(config.SSL_CERT_PATH)
            logger.info(f"SSL: загружен сертификат {config.SSL_CERT_PATH}")
        except Exception as e:
            logger.warning(f"SSL: не удалось загрузить {config.SSL_CERT_PATH}: {e}")
    _ssl_ctx = ctx
    return ctx


async def get_session() -> aiohttp.ClientSession:
    global _session
    if _session is None or _session.closed:
        connector = aiohttp.TCPConnector(ssl=_make_ssl(), limit=50)
        _session = aiohttp.ClientSession(
            connector=connector,
            headers={"Authorization": config.BOT_TOKEN},
            timeout=aiohttp.ClientTimeout(total=60),
        )
    return _session


async def close_session() -> None:
    global _session
    if _session and not _session.closed:
        await _session.close()
        _session = None


async def _request(method: str, path: str, *, params=None, json_body=None,
                   retry: int = MAX_RETRIES) -> tuple[int, Any]:
    last_error = None
    for attempt in range(retry + 1):
        try:
            s = await get_session()
            url = f"{BASE}{path}"
            async with s.request(method, url, params=params or {}, json=json_body) as r:
                text = await r.text()
                try:
                    data = await r.json(content_type=None)
                except Exception:
                    if r.status >= 400:
                        logger.error(
                            f"MAX API {method} {path} → {r.status}: "
                            f"non-JSON response: {text[:500]}"
                        )
                    data = text
                if r.status >= 400:
                    logger.error(
                        f"MAX API {method} {path} → {r.status}: {text[:500]}"
                    )
                    if r.status in (500, 502, 503, 504) and attempt < retry:
                        last_error = f"HTTP {r.status}"
                        await asyncio.sleep(RETRY_BACKOFF * (2 ** attempt))
                        continue
                    return r.status, data
                return r.status, data
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            last_error = str(e)
            if attempt < retry:
                await asyncio.sleep(RETRY_BACKOFF * (2 ** attempt))
                continue
            raise
    logger.error(f"MAX API {method} {path} failed after {retry} retries: {last_error}")
    return 500, f"request failed: {last_error}"


# ---------- Кнопки и клавиатура ----------
def button(text: str, payload: str) -> dict:
    return {"type": "callback", "text": text, "payload": payload}


def keyboard_attachment(rows: list[list[dict]]) -> dict:
    return {"type": "inline_keyboard", "payload": {"buttons": rows}}


# ---------- Отправка сообщений ----------
async def send_message(chat_id: int | None, text: str, rows: list[list[dict]] | None = None,
                       fmt: str = "markdown") -> bool:
    """Отправляет сообщение в чат."""
    if chat_id is None:
        logger.error("send_message: chat_id is None!")
        return False

    try:
        chat_id = int(chat_id)
    except (ValueError, TypeError):
        logger.error(f"send_message: invalid chat_id type: {type(chat_id)}, value={chat_id}")
        return False

    if chat_id <= 0:
        logger.error(f"send_message: invalid chat_id value: {chat_id}")
        return False

    body: dict = {"text": text, "format": fmt}
    if rows:
        body["attachments"] = [keyboard_attachment(rows)]

    status, data = await _request("POST", "/messages", params={"chat_id": chat_id}, json_body=body)

    if status == 200:
        logger.info(f"OK message → chat {chat_id}")
        return True
    logger.warning(f"send_message failed chat={chat_id} status={status}")
    return False


async def answer_callback(callback_id: str, chat_id: int | None = None) -> None:
    """Ответ на callback (убирает «часики»).

    В MAX API нет отдельного endpoint для answer_callback — просто логируем.
    Если нужно отправить текст в ответ на callback, используйте send_message.
    """
    if not callback_id:
        return
    logger.debug(f"answer_callback: cb_id={callback_id}, chat_id={chat_id}")


# ---------- Long Polling ----------
async def get_updates(marker: int | None = None, timeout: int = 25) -> tuple[list[dict], int | None]:
    params: dict = {"timeout": timeout}
    if marker is not None:
        params["marker"] = marker
    status, data = await _request("GET", "/updates", params=params)
    if status != 200 or not isinstance(data, dict):
        return [], marker
    updates = data.get("updates", []) or []
    new_marker = data.get("marker", marker)
    return updates, new_marker


# ---------- Информация о боте ----------
async def get_me() -> dict | None:
    status, data = await _request("GET", "/me")
    return data if status == 200 else None


async def set_commands(commands: list[dict]) -> None:
    await _request("PATCH", "/me/commands", json_body={"commands": commands})


async def send_document(chat_id: int, file_path: str, caption: str = "") -> bool:
    """Отправляет файл в чат через MAX API."""
    import os
    s = await get_session()
    headers = {"Authorization": config.BOT_TOKEN}
    try:
        with open(file_path, "rb") as f:
            data = aiohttp.FormData()
            data.add_field("file", f, filename=os.path.basename(file_path))
            async with s.post(f"{BASE}/uploads?type=file", data=data, headers=headers) as r:
                if r.status != 200:
                    body = await r.text()
                    logger.error(f"upload file {r.status}: {body[:300]}")
                    return False
                result = await r.json()
                token = result.get("token") or result.get("file_token")
                if not token:
                    logger.error(f"upload file: no token in {result}")
                    return False
    except Exception as e:
        logger.exception(f"upload file error: {e}")
        return False
    body = {
        "text": caption or "",
        "attachments": [{"type": "file", "payload": {"token": token}}],
    }
    status, _ = await _request("POST", "/messages",
                               params={"chat_id": chat_id},
                               json_body=body)
    if status == 200:
        logger.info(f"OK file sent → chat {chat_id}")
        return True
    logger.warning(f"send_document failed chat={chat_id} status={status}")
    return False
