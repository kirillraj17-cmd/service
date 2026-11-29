from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ParsedItem:
    """
    Результат разбора одного элемента текста работ/запчастей.

    Ожидаемый формат в legacy-тексте:
        Название Цена, Название Цена

    Также поддерживаются разделители:
        - запятая ","
        - точка с запятой ";"
        - перевод строки "\n"

    Примеры:
        Замена масла 500
        Масло Motul 2500
        2 шт Фильтр 1200
        Техническое обслуживание 10200
    """
    raw: str
    name: str
    price: float
    quantity: float


_EMPTY_TOKENS = {
    "",
    "-",
    "—",
    "–",
    "нет",
    "none",
    "null",
}

# Разделяем исходный текст по запятым, точкам с запятой и переводам строки.
# ВАЖНО: не схлопываем пробелы до split, иначе теряется \n.
_SPLIT_RE = re.compile(r"[,\n;]+")

# Количество в начале:
#   2 шт Фильтр 1200
#   2шт Фильтр 1200
#   2 x Фильтр 1200
#   2× Фильтр 1200
_QTY_RE = re.compile(
    r"^\s*(?P<qty>\d+(?:[.,]\d+)?)\s*(?:шт\.?|штук|x|×|\*)\s+",
    re.IGNORECASE,
)

# Цена в конце:
#   Масло Motul 2500
#   Фильтр 1 200
#   Фильтр 1\u00A0200
#   Фильтр 1,5
#   Фильтр 1.5
#   Фильтр 1200 руб.
#   Фильтр 1200₽
#   Фильтр 1200 р.
_PRICE_RE = re.compile(
    r"(?:^|\s)(?P<price>\d+(?:[\s\u00A0]?\d{3})*(?:[.,]\d{1,2})?)"
    r"\s*(?:руб\.?|₽|р\.?)?\s*$",
    re.IGNORECASE,
)


def _normalize_line_breaks(value: str) -> str:
    """
    Приводит разные переводы строк к одному виду "\n".
    """
    return str(value or "").replace("\r\n", "\n").replace("\r", "\n")


def _clean_spaces(value: str) -> str:
    """
    Сжимает повторяющиеся пробелы и убирает крайние пробелы.

    ВАЖНО:
    - эту функцию нужно вызывать уже ПОСЛЕ разделения на сегменты,
      иначе она схлопнет "\n" в пробел и потеряет границу элементов.
    """
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _is_empty_token(value: str) -> bool:
    """
    Понимает, является ли сегмент пустым служебным значением.
    """
    cleaned = _clean_spaces(value)
    return cleaned.lower() in _EMPTY_TOKENS


def _parse_number(value: str) -> float:
    """
    Безопасно парсит число.

    Поддерживает:
    - 500
    - 1 200
    - 1\u00A0200
    - 1,5
    - 1.5
    """
    raw = str(value or "").strip()
    if not raw:
        return 0.0

    # Убираем обычные и неразрывные пробелы внутри числа.
    raw = re.sub(r"[\s\u00A0]", "", raw)

    # Десятичный разделитель приводим к точке.
    raw = raw.replace(",", ".")

    # Если случайно осталось несколько точек, оставляем последнюю как десятичную.
    # Например: "1.200.500" -> "1200.500"
    if raw.count(".") > 1:
        head, tail = raw.rsplit(".", 1)
        raw = head.replace(".", "") + "." + tail

    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.0


def parse_items(text: str | None) -> list[ParsedItem]:
    """
    Разбирает текстовое поле работ/запчастей в список нормализованных элементов.

    Правила:
    - пустое значение / "-" / "нет" -> пустой список;
    - разделители: запятая, точка с запятой, перевод строки;
    - цена ожидается в конце элемента;
    - количество может быть в начале: "2 шт Фильтр 1200";
    - если цена не распознана, price = 0.

    Примеры:
        "Замена масла 500, замена фильтра 800"
        "Масло Motul 2500\nФильтр 1200"
        "ТО 10000;замена фильтра 800"
        "2 шт Фильтр 1200"
    """
    if text is None:
        return []

    source = _normalize_line_breaks(str(text))

    if _is_empty_token(source):
        return []

    # Сначала режем по запятым / точкам с запятой / переводам строки.
    # Только потом чистим пробелы внутри каждого сегмента.
    segments = [seg for seg in _SPLIT_RE.split(source) if not _is_empty_token(seg)]

    items: list[ParsedItem] = []

    for segment in segments:
        raw = _clean_spaces(segment)
        if not raw or _is_empty_token(raw):
            continue

        quantity = 1.0
        working = raw

        # 1. Пробуем вытащить количество из начала.
        qty_match = _QTY_RE.match(working)
        if qty_match:
            quantity = _parse_number(qty_match.group("qty"))
            if quantity <= 0:
                quantity = 1.0
            working = working[qty_match.end():].strip()

        price = 0.0
        name = working

        # 2. Пробуем вытащить цену из конца.
        price_match = _PRICE_RE.search(working)
        if price_match:
            price = _parse_number(price_match.group("price"))
            name = working[:price_match.start()].strip()

        name = _clean_spaces(name)

        # Если после отсечения цены ничего не осталось, используем исходный сегмент как имя.
        if not name:
            name = raw

        items.append(
            ParsedItem(
                raw=raw,
                name=name,
                price=price,
                quantity=quantity,
            )
        )

    return items