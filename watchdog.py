"""Watchdog для главного бота MAX."""
import asyncio
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from logging.handlers import RotatingFileHandler
import logging
import aiohttp
import config

CHECK_INTERVAL = 5
RESTART_DELAY = 5
HEARTBEAT_TIMEOUT = 60
POLLING_HEARTBEAT_TIMEOUT = 90
KILL_TIMEOUT = 10
MAX_RESTARTS_IN_WINDOW = 5
WINDOW_MINUTES = 10
MAX_STORM_NOTIFICATIONS = 3
STORM_PAUSE_SECONDS = 300
BOT_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot.py")
HEARTBEAT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot.heartbeat")
POLLING_HEARTBEAT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot.polling.heartbeat")

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(message)s",
    handlers=[
        RotatingFileHandler("watchdog.log", maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger("watchdog")


async def send_max_message(chat_id: int, text: str) -> bool:
    url = f"{config.BASE_URL.rstrip('/')}/messages"
    headers = {
        "Authorization": config.BOT_TOKEN,
        "Content-Type": "application/json",
    }
    params = {"chat_id": chat_id}
    body = {"text": text, "format": "markdown"}
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(url, params=params, json=body, headers=headers, timeout=15) as r:
                if r.status == 200:
                    logger.info(f"Уведомление отправлено в чат {chat_id}")
                    return True
                body_text = await r.text()
                logger.error(f"MAX API {r.status}: {body_text[:300]}")
                return False
    except Exception as e:
        logger.exception(f"Ошибка отправки уведомления: {e}")
        return False


def notify_owner(text: str):
    chat_id = get_owner_chat_id()
    if not chat_id:
        logger.warning("Не могу уведомить владельца: нет chat_id")
        return
    asyncio.run(send_max_message(chat_id, text))


def get_owner_chat_id() -> int | None:
    try:
        import sqlite3
        conn = sqlite3.connect(config.DB_PATH)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT chat_id FROM user_chats WHERE user_id = ?",
            (config.OWNER_ID,),
        ).fetchone()
        conn.close()
        return row["chat_id"] if row else None
    except Exception as e:
        logger.error(f"Ошибка чтения chat_id владельца: {e}")
        return None


def _file_age(path: str) -> float | None:
    if not os.path.exists(path):
        return None
    try:
        return time.time() - os.path.getmtime(path)
    except Exception:
        return None


def _remove_file(path: str):
    try:
        if os.path.exists(path):
            os.remove(path)
    except Exception:
        pass


def heartbeat_age() -> float | None:
    return _file_age(HEARTBEAT_FILE)


def polling_heartbeat_age() -> float | None:
    return _file_age(POLLING_HEARTBEAT_FILE)


def clear_heartbeats():
    _remove_file(HEARTBEAT_FILE)
    _remove_file(POLLING_HEARTBEAT_FILE)


class BotRunner:
    def __init__(self):
        self.process: subprocess.Popen | None = None
        self.started_at: datetime | None = None
        self.crash_times: list[datetime] = []
        self.storm_notifications_sent = 0

    def start(self):
        clear_heartbeats()
        logger.info(f"Запускаю {BOT_SCRIPT}")
        self.process = subprocess.Popen(
            [sys.executable, "-u", BOT_SCRIPT],
            cwd=os.path.dirname(BOT_SCRIPT),
            stdout=sys.stdout,
            stderr=sys.stderr,
        )
        self.started_at = datetime.now()
        logger.info(f"Бот запущен, PID={self.process.pid}")

    def is_alive(self) -> bool:
        if self.process is None:
            return False
        return self.process.poll() is None

    def stop(self):
        if not self.process:
            return
        if self.process.poll() is not None:
            self.process = None
            return
        logger.info(f"Останавливаю бота (PID={self.process.pid})...")
        self.process.terminate()
        try:
            self.process.wait(timeout=KILL_TIMEOUT)
            logger.info("Бот завершился корректно")
        except subprocess.TimeoutExpired:
            logger.warning("Бот не отвечает на terminate, убиваю (kill)")
            self.process.kill()
            try:
                self.process.wait(timeout=5)
                logger.info("Бот убит")
            except subprocess.TimeoutExpired:
                logger.error("Не удалось убить бота даже через kill!")
        self.process = None

    def uptime(self) -> float:
        if not self.started_at:
            return 0
        return (datetime.now() - self.started_at).total_seconds()

    def record_crash(self, exit_code: int | None, reason: str = "падение") -> int:
        now = datetime.now()
        logger.warning(
            f"Бот остановлен. Причина: {reason}. Exit code: {exit_code}. "
            f"Uptime: {self.uptime():.0f} сек."
        )
        self.crash_times.append(now)
        cutoff = now - timedelta(minutes=WINDOW_MINUTES)
        self.crash_times = [t for t in self.crash_times if t >= cutoff]
        return len(self.crash_times)

    def is_storm(self) -> bool:
        return len(self.crash_times) >= MAX_RESTARTS_IN_WINDOW

    def notify_storm(self, reason: str):
        if self.storm_notifications_sent >= MAX_STORM_NOTIFICATIONS:
            logger.warning("Лимит уведомлений о шторме исчерпан")
            return
        self.storm_notifications_sent += 1
        text = (
            f"🚨 *Бот MAX нестабилен!*\n\n"
            f"Причина: {reason}\n"
            f"Остановок за {WINDOW_MINUTES} мин: {len(self.crash_times)}\n"
            f"Уведомление {self.storm_notifications_sent} из {MAX_STORM_NOTIFICATIONS}.\n\n"
            f"Проверьте `bot.log` и `watchdog.log`."
        )
        notify_owner(text)


def main():
    logger.info("=" * 60)
    logger.info("Watchdog запущен")
    logger.info(f"Проверка каждые {CHECK_INTERVAL} сек")
    logger.info(f"Общий heartbeat timeout: {HEARTBEAT_TIMEOUT} сек")
    logger.info(f"Polling heartbeat timeout: {POLLING_HEARTBEAT_TIMEOUT} сек")
    logger.info(f"Пауза перед перезапуском: {RESTART_DELAY} сек")
    logger.info(f"Порог шторма: {MAX_RESTARTS_IN_WINDOW} за {WINDOW_MINUTES} мин")
    logger.info(f"Скрипт бота: {BOT_SCRIPT}")
    logger.info("=" * 60)

    runner = BotRunner()
    try:
        while True:
            if not runner.is_alive():
                if runner.process is not None:
                    exit_code = runner.process.returncode
                    crashes = runner.record_crash(exit_code, "падение процесса")
                    if runner.is_storm():
                        runner.notify_storm("падение процесса")
                    if crashes >= MAX_RESTARTS_IN_WINDOW * 2:
                        logger.error(f"Слишком много падений, пауза {STORM_PAUSE_SECONDS} сек")
                        time.sleep(STORM_PAUSE_SECONDS)
                        runner.crash_times.clear()
                        runner.storm_notifications_sent = 0
                if runner.process is not None:
                    logger.info(f"Пауза {RESTART_DELAY} сек перед перезапуском...")
                    time.sleep(RESTART_DELAY)
                try:
                    runner.start()
                except Exception as e:
                    logger.exception(f"Не удалось запустить бота: {e}")
                    time.sleep(RESTART_DELAY)
                time.sleep(CHECK_INTERVAL)
                continue

            hb_age = heartbeat_age()
            uptime = runner.uptime()
            if hb_age is None:
                if uptime > HEARTBEAT_TIMEOUT:
                    logger.error(
                        f"⚠️ Общий heartbeat не появился за {uptime:.0f} сек — "
                        f"бот завис на старте. Убиваю."
                    )
                    runner.stop()
                    crashes = runner.record_crash(None, "зависание на старте")
                    if runner.is_storm():
                        runner.notify_storm("зависание на старте")
                    time.sleep(RESTART_DELAY)
                    runner.start()
                    time.sleep(CHECK_INTERVAL)
                    continue
            elif hb_age > HEARTBEAT_TIMEOUT:
                logger.error(
                    f"⚠️ Общий heartbeat устарел: {hb_age:.0f} сек. "
                    f"Event loop заблокирован. Убиваю."
                )
                runner.stop()
                crashes = runner.record_crash(None, "зависание event loop")
                if runner.is_storm():
                    runner.notify_storm("зависание event loop")
                time.sleep(RESTART_DELAY)
                runner.start()
                time.sleep(CHECK_INTERVAL)
                continue

            poll_age = polling_heartbeat_age()
            if poll_age is None:
                if uptime > POLLING_HEARTBEAT_TIMEOUT:
                    logger.error(
                        f"⚠️ Polling heartbeat не появился за {uptime:.0f} сек — "
                        f"polling не работает. Убиваю."
                    )
                    runner.stop()
                    crashes = runner.record_crash(None, "polling не работает")
                    if runner.is_storm():
                        runner.notify_storm("polling не работает")
                    time.sleep(RESTART_DELAY)
                    runner.start()
            elif poll_age > POLLING_HEARTBEAT_TIMEOUT:
                logger.error(
                    f"⚠️ Polling heartbeat устарел: {poll_age:.0f} сек. "
                    f"Event loop жив, но polling завис. Убиваю."
                )
                runner.stop()
                crashes = runner.record_crash(None, "polling завис")
                if runner.is_storm():
                    runner.notify_storm("polling завис")
                time.sleep(RESTART_DELAY)
                runner.start()
            else:
                logger.debug(f"Heartbeats OK: общий={hb_age:.0f}с, polling={poll_age:.0f}с")

            time.sleep(CHECK_INTERVAL)

    except KeyboardInterrupt:
        logger.info("Watchdog остановлен вручную (Ctrl+C)")
    finally:
        runner.stop()
        logger.info("Watchdog завершён")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        logger.exception(f"Критическая ошибка watchdog: {e}")
        sys.exit(1)
