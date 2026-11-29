from __future__ import annotations

from datetime import datetime


class SystemClock:
    """
    Реальная системные часы.

    Используется в проде.
    В тестах можно заменить на FixedClock.
    """

    def now(self) -> datetime:
        return datetime.now()