from __future__ import annotations

from typing import Any, Protocol


class Notifier(Protocol):
    """
    Порт уведомлений.

    Пока не используется в пакете 2, но заложен на будущее:
    - MAX-бот;
    - email;
    - SMS;
    - web push;
    - Telegram/WhatsApp.
    """

    async def send_text(
        self,
        recipient_id: str,
        text: str,
        metadata: dict[str, Any] | None = None,
    ) -> bool:
        ...


class NoopNotifier:
    """
    Заглушка уведомлений.

    Используется в тестах и на этапе, когда уведомления ещё не подключены.
    """

    async def send_text(
        self,
        recipient_id: str,
        text: str,
        metadata: dict[str, Any] | None = None,
    ) -> bool:
        return True