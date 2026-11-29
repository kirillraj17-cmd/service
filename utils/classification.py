"""Классификация техники по кубатуре двигателя."""
import re


def _extract_cc(model_upper: str) -> int:
    m = (model_upper or "").upper()

    nums = re.findall(r"\b(\d{2,4})\b", m)
    KNOWN = [110, 125, 150, 200, 250, 300, 350, 400, 450, 500,
             550, 600, 625, 650, 700, 750, 800, 850, 900, 1000, 1100, 1250]
    found = []
    for n in nums:
        ni = int(n)
        if ni in KNOWN:
            found.append(ni)
    if found:
        return max(found)

    m2 = m.replace(" ", "")
    for letter, base in [("X", 100), ("U", 100), ("Z", 100)]:
        for match in re.finditer(rf"{letter}(\d+)", m2):
            n = match.group(1)
            try:
                ni = int(n)
            except ValueError:
                continue
            if letter == "X":
                if ni in (4, 5, 6, 8, 10):
                    return ni * 100
            elif letter == "U":
                if ni in (8, 10):
                    return ni * 100
            elif letter == "Z":
                if ni in (6, 8, 10):
                    return ni * 100

    cf = re.search(r"CF(\d{2,4})", m2)
    if cf:
        ni = int(cf.group(1))
        if ni in KNOWN:
            return ni
        if 100 <= ni <= 1250:
            return ni

    return 0


def _model_to_cc_category(model: str) -> str:
    m = (model or "").upper().strip()

    if not m or m == "БЕЗ МОДЕЛИ" or m == "ОБЩАЯ":
        return "Прочее / Без модели"

    if any(x in m for x in ("LH", "SM1000", "SM23", "SM24")):
        return "Генераторы / Прочее"

    if any(x in m for x in ("UFORCE", "ZFORCE")):
        return "UTV / Side-by-Side"

    if any(x in m for x in ("NK", "MT", "GT", "SR", "CLX", "TRG",
                            "JETMAX", "LEADER", "TK")):
        return "Мотоциклы"

    cc = _extract_cc(m)
    if cc > 0:
        if cc <= 125: return "110"
        if cc <= 175: return "150"
        if cc <= 220: return "200"
        if cc <= 280: return "250"
        if cc <= 330: return "300"
        if cc <= 380: return "350"
        if cc <= 430: return "400"
        if cc <= 480: return "450"
        if cc <= 540: return "500"
        if cc <= 580: return "550"
        if cc <= 620: return "600"
        if cc <= 640: return "625"
        if cc <= 680: return "650"
        if cc <= 730: return "700"
        if cc <= 780: return "750"
        if cc <= 850: return "800"
        if cc <= 950: return "900"
        if cc <= 1050: return "1000"
        if cc <= 1150: return "1100"
        return "1250"

    if any(x in m for x in ("1250", "800", "700", "650", "450",
                            "400", "300", "250", "150")):
        return "Мотоциклы"

    return "Прочее"


CC_ORDER = [
    "110", "150", "200", "250", "300", "350", "400", "450", "500",
    "550", "600", "625", "650", "700", "750", "800", "900", "1000",
    "1100", "1250",
    "UTV / Side-by-Side",
    "Мотоциклы",
    "Генераторы / Прочее",
    "Прочее",
    "Прочее / Без модели",
]
