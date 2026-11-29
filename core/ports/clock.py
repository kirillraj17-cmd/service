from __future__ import annotations

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    """
    Порт времени.

    Нужен, чтобы домен/сервисы не зависели напрямую от datetime.now().
    В тестах можно подставить фиксированное время.
    """

    def now(self) -> datetime:
        ...