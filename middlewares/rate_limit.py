"""Защита от спама (throttle).

Ограничивает частоту действий пользователя: не чаще 1 раза в 0.5 секунды.
"""
import logging
import threading
import time

logger = logging.getLogger(__name__)

_last_action: dict[int, float] = {}
_lock = threading.Lock()

MIN_INTERVAL = 0.5


class RateLimitError(Exception):
    """Слишком частые действия."""
    pass


def check_rate_limit(user_id: int | str, interval: float = MIN_INTERVAL) -> None:
    if not user_id:
        return
    now = time.time()
    with _lock:
        last = _last_action.get(user_id, 0)
        if now - last < interval:
            logger.debug(f"Rate limit: user {user_id} too fast ({now - last:.2f}s)")
            raise RateLimitError("Слишком частые действия, подождите")
        _last_action[user_id] = now


def reset_rate_limit(user_id: int) -> None:
    with _lock:
        _last_action.pop(user_id, None)


def cleanup(max_age: float = 3600) -> None:
    now = time.time()
    with _lock:
        to_remove = [uid for uid, ts in _last_action.items() if now - ts > max_age]
        for uid in to_remove:
            del _last_action[uid]
    if to_remove:
        logger.debug(f"Rate limit cleanup: removed {len(to_remove)} entries")
