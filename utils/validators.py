"""Валидация и парсинг пользовательского ввода."""
import re
from datetime import datetime, time
from config import TZ


WEEKDAY_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def normalize_phone(raw):
    """Нормализует номер телефона к формату +7XXXXXXXXXX."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 11 and digits[0] in ("7", "8"):
        digits = "7" + digits[1:]
    elif len(digits) == 10:
        digits = "7" + digits
    else:
        return None
    return "+" + digits


def parse_date(text):
    """Парсит дату в формате ДД.ММ.ГГГГ."""
    try:
        return datetime.strptime(text.strip(), "%d.%m.%Y").date()
    except (ValueError, AttributeError):
        return None


def parse_time(text):
    """Парсит время в формате ЧЧ:ММ."""
    m = re.search(r"(\d{1,2}):(\d{2})", text or "")
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    return time(h, mi) if 0 <= h <= 23 and 0 <= mi <= 59 else None


def is_past(d, t):
    """Проверяет, прошло ли уже указанное время."""
    now = datetime.now(TZ)
    dt_aware = datetime.combine(d, t, tzinfo=TZ)
    return dt_aware <= now

