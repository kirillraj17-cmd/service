"""Запуск веб-сервера для СЕРВИС.

Запускать отдельно от бота:
    python run_web.py

Доступ:
    Локально:         http://localhost:8000
    Из локальной сети: http://<IP-этого-ПК>:8000

Дополнительно:
    WEB_HOST=0.0.0.0  — слушать все интерфейсы (по умолчанию, для локальной сети)
    WEB_PORT=8000     — порт
    CORE_SYNC_ENABLED=0/1
"""

import os
import socket
import sys
import logging

# Инициализация .env / config
import config  # noqa: F401

from infra.logging_config import setup_logging

setup_logging(log_file="webapp.log")
logger = logging.getLogger("webapp")


def _core_sync_enabled() -> bool:
    """Проверяет, включена ли автоматическая core-синхронизация."""
    raw = os.getenv("CORE_SYNC_ENABLED", "1").strip().lower()
    return raw not in {"0", "false", "no", "off", "disable", "disabled"}


def _install_core_sync() -> None:
    """Безопасно устанавливает legacy sync bootstrap для db.bookings."""
    if not _core_sync_enabled():
        logger.info("[core-sync] Автоматическая core-синхронизация отключена через CORE_SYNC_ENABLED=0")
        return
    try:
        from core.infrastructure.adapters.legacy_sync_bootstrap import (
            install as install_core_sync,
        )
        installed = install_core_sync("db.bookings")
        if installed:
            logger.info("[core-sync] Legacy sync bootstrap успешно установлен для db.bookings")
        else:
            logger.info(
                "[core-sync] Legacy sync bootstrap не установил новые обёртки"
            )
    except Exception as e:
        logger.warning(f"[core-sync] Не удалось установить legacy sync bootstrap: {e}")


def _get_lan_ip() -> str | None:
    """Определяет IP этого ПК в локальной сети."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    return None


def main():
    try:
        import uvicorn
    except ImportError:
        print("Не установлен uvicorn. Установите зависимости:")
        print("   pip install -r requirements.txt")
        sys.exit(1)

    _install_core_sync()

    host = os.getenv("WEB_HOST", "0.0.0.0").strip() or "0.0.0.0"
    port = int(os.getenv("WEB_PORT", "8000"))
    lan_ip = _get_lan_ip()

    print("СЕРВИС: веб-панель запускается")
    print(f"   Локально:        http://localhost:{port}")
    if lan_ip:
        print(f"   В локальной сети: http://{lan_ip}:{port}")
    else:
        print(f"   В локальной сети: http://<IP-этого-ПК>:{port}  (узнайте через: ipconfig)")
    if host not in ("0.0.0.0", "::"):
        print(f"   Внимание: WEB_HOST={host} — доступ из сети ограничен. Для локальной сети задайте WEB_HOST=0.0.0.0")
    print(f"   Логи: webapp.log")
    print(f"   Core-sync: {'включён' if _core_sync_enabled() else 'отключён'}")
    print()
    print("   Для доступа с других ПК в той же сети откройте порт в брандмауэре Windows:")
    print(f"     New-NetFirewallRule -DisplayName \"СЕРВИС Web\" -Direction Inbound -Protocol TCP -LocalPort {port} -Action Allow")
    print("   (выполнить в PowerShell от имени администратора один раз)")
    print()
    print("   Остановить: Ctrl+C")
    print()

    uvicorn.run(
        "webapp.server:app",
        host=host,
        port=port,
        reload=False,
        log_level="info",
        access_log=False,
    )


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nОстановлено вручную")
