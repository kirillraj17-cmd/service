import os
from datetime import timedelta
from zoneinfo import ZoneInfo


def _load_env():
    p = os.path.join(os.path.dirname(__file__), ".env")
    if not os.path.exists(p):
        return
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip())


_load_env()


def _require(n):
    v = os.getenv(n, "").strip()
    if not v:
        raise RuntimeError(f"Missing {n}")
    return v


def _int(n, d):
    try:
        return int(os.getenv(n, str(d)))
    except ValueError:
        return d


def _flag(n, d=True):
    return os.getenv(n, str(d)).strip().lower() in ("1", "true", "yes", "y")


def _ids(n):
    r = set()
    for p in os.getenv(n, "").replace(";", ",").split(","):
        p = p.strip()
        if p.lstrip("-").isdigit():
            r.add(int(p))
    return r


BOT_TOKEN = _require("BOT_TOKEN")
OWNER_ID = int(_require("OWNER_ID"))
BASE_URL = os.getenv("BASE_URL", "https://platform-api2.max.ru").strip().rstrip("/")
DB_PATH = os.getenv("DB_PATH", os.path.join(os.path.dirname(__file__), "servicebot.sqlite3"))
TIMEZONE = os.getenv("TIMEZONE", "Europe/Moscow")
TZ = ZoneInfo(TIMEZONE)
CURRENCY = os.getenv("CURRENCY", "₽")

NOTIFY_ON_CONFIRMATION = _flag("NOTIFY_ON_CONFIRMATION", True)
NOTIFY_ON_CANCELLATION = _flag("NOTIFY_ON_CANCELLATION", True)
REMINDER_BEFORE_VISIT = _flag("REMINDER_BEFORE_VISIT", True)
REMINDER_24H = timedelta(hours=24)
REMINDER_1H = timedelta(hours=1)
MAINTENANCE_REMINDER_DAYS = _int("MAINTENANCE_REMINDER_DAYS", 180)
MAINTENANCE_COOLDOWN_DAYS = _int("MAINTENANCE_COOLDOWN_DAYS", 30)

WORK_HOUR_START = _int("WORK_HOUR_START", 9)
WORK_HOUR_END = _int("WORK_HOUR_END", 21)
SLOT_MINUTES = _int("SLOT_MINUTES", 180)
WORK_DAYS = _ids("WORK_DAYS") or {0, 1, 2, 3, 4, 5, 6}
BOOKING_DAYS_AHEAD = _int("BOOKING_DAYS_AHEAD", 14)
SERVICE_POSTS = _int("SERVICE_POSTS", 1)
WORK_SLOTS = [9, 12, 15, 18]

VEHICLES = ["Квадроцикл", "Мотоцикл", "Гидроцикл", "Снегоход"]
SERVICE_DURATIONS = {
    "Диагностика": _int("DUR_DIAGNOSTIC", 30),
    "Техобслуживание": _int("DUR_MAINTENANCE", 60),
    "Ремонт": _int("DUR_REPAIR", 120),
}
SERVICES = list(SERVICE_DURATIONS.keys())

SERVICE_PRICES = {
    "Диагностика": _int("PRICE_DIAGNOSTIC", 1500),
    "Техобслуживание": _int("PRICE_MAINTENANCE", 5000),
    "Ремонт": _int("PRICE_REPAIR", 10000),
}


def service_price(service: str) -> int:
    return SERVICE_PRICES.get(service, 0)


NORM_HOUR_PRICE = _int("NORM_HOUR_PRICE", 3000)
PARTS_CSV_PATH = os.getenv("PARTS_CSV_PATH", "parts.csv")
WORKS_CSV_PATH = os.getenv("WORKS_CSV_PATH", "works.csv")

DEFAULT_MASTERS = [
    {"id": 1, "name": "Иван Петров"},
    {"id": 2, "name": "Сергей Сидоров"},
    {"id": 3, "name": "Алексей Кузнецов"},
]

SERVICE_NAME = os.getenv("SERVICE_NAME", "СЕРВИС")
SERVICE_ADDRESS = os.getenv("SERVICE_ADDRESS", "г.Липецк ул.Московская 79В(ОРАНЖ-МОТО)")
SERVICE_PHONE = os.getenv("SERVICE_PHONE", "+7 (910) 739-22-32")
SERVICE_HOURS = os.getenv("SERVICE_HOURS", "Ежедневно 9:00–19:00")
SERVICE_MAP_URL = os.getenv(
    "SERVICE_MAP_URL",
    "https://yandex.ru/profile/31466789792?lang=ru&no-distribution=1&view-state=mini&source=wizbiz_new_map_single"
)
STATUS_IN_PROGRESS = "in_progress"

SSL_CERT_PATH = os.getenv("SSL_CERT_PATH", "").strip() or None
