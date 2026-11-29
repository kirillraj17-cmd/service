"""Генерация и хранение заказ-нарядов (2 типа).

Типы:
- regular   — обычный заказ-наряд (шаблон 1)
- warranty  — заказ-наряд по гарантии (шаблон 2)

Шаблоны (приоритет по наличию):
- HTML: templates_docs/work_order_template_regular.htm|.html (обычный),
        templates_docs/work_order_template_warranty.htm|.html (гарантия)
  Также поддерживаются старые имена work_order_template.htm|.html как шаблон обычного.
- DOCX: templates_docs/work_order_template_regular.docx, ..._warranty.docx (валидный OOXML)
"""
from __future__ import annotations

import html
import logging
import re
import shutil
from datetime import datetime
from pathlib import Path

from webapp.api import bookings as bookings_api

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = BASE_DIR / "templates_docs"
OUTPUT_DIR = BASE_DIR / "data" / "work_orders"

REGULAR_HTML = [
    TEMPLATE_DIR / "work_order_template_regular.htm",
    TEMPLATE_DIR / "work_order_template_regular.html",
    TEMPLATE_DIR / "work_order_template.htm",
    TEMPLATE_DIR / "work_order_template.html",
]
WARRANTY_HTML = [
    TEMPLATE_DIR / "work_order_template_warranty.htm",
    TEMPLATE_DIR / "work_order_template_warranty.html",
]
REGULAR_DOCX = [
    TEMPLATE_DIR / "work_order_template_regular.docx",
    TEMPLATE_DIR / "work_order_template.docx",
]
WARRANTY_DOCX = [
    TEMPLATE_DIR / "work_order_template_warranty.docx",
]


def _ensure_dirs() -> None:
    TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def _norm_type(order_type: str | None) -> str:
    t = (order_type or "regular").strip().lower()
    if t in ("warranty", "garantia", "guarantee", "gar", "гарантия", "w"):
        return "warranty"
    return "regular"


def _pick_existing(paths) -> Path | None:
    for p in paths:
        try:
            if p.exists() and p.is_file() and p.stat().st_size > 0:
                return p
        except Exception:
            pass
    return None


def _is_valid_docx(path: Path) -> bool:
    try:
        import zipfile
        with zipfile.ZipFile(path) as z:
            return "word/document.xml" in z.namelist()
    except Exception:
        return False


def _html_template_path(order_type: str = "regular") -> Path | None:
    t = _norm_type(order_type)
    if t == "warranty":
        p = _pick_existing(WARRANTY_HTML)
        if p:
            return p
        return _pick_existing(REGULAR_HTML)
    return _pick_existing(REGULAR_HTML)


def has_custom_template(order_type: str | None = None) -> bool:
    if order_type:
        t = _norm_type(order_type)
        if _html_template_path(t):
            return True
        for p in (WARRANTY_DOCX if t == "warranty" else REGULAR_DOCX):
            if p.exists() and _is_valid_docx(p):
                return True
        return False
    return bool(_html_template_path("regular") or _html_template_path("warranty"))


def work_order_path(bid: int, order_type: str = "regular") -> Path:
    _ensure_dirs()
    t = _norm_type(order_type)
    for ext in (".doc", ".docx", ".html"):
        p = OUTPUT_DIR / f"work_order_{t}_{int(bid)}{ext}"
        if p.exists():
            return p
    if t == "regular":
        for ext in (".doc", ".docx", ".html"):
            p = OUTPUT_DIR / f"work_order_{int(bid)}{ext}"
            if p.exists():
                return p
    if _html_template_path(t):
        return OUTPUT_DIR / f"work_order_{t}_{int(bid)}.doc"
    return OUTPUT_DIR / f"work_order_{t}_{int(bid)}.docx"


def _fmt_money_int(v) -> int:
    try:
        return int(round(float(v or 0)))
    except Exception:
        try:
            return int(v or 0)
        except Exception:
            return 0


def _fmt_money_num(v) -> str:
    n = _fmt_money_int(v)
    return f"{n:,}".replace(",", "\u00A0")


def _fmt_money_plain(v) -> str:
    return f"{_fmt_money_int(v)} ₽"


def _fmt_num_plain(v) -> str:
    try:
        x = float(v or 0)
    except Exception:
        x = 0.0
    if abs(x - round(x)) < 1e-9:
        return str(int(round(x)))
    s = f"{x:.3f}".rstrip("0").rstrip(".")
    return s.replace(".", ",")


def _fmt_date_dmy(value: str | None) -> str:
    s = (value or "").strip()
    if not s:
        return ""
    if re.match(r"^\d{2}\.\d{2}\.\d{4}$", s):
        return s
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f"):
        try:
            return datetime.strptime(s[:26], fmt).strftime("%d.%m.%Y")
        except Exception:
            pass
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").strftime("%d.%m.%Y")
    except Exception:
        return s


def _num_to_words_ru(n: int) -> str:
    try:
        n = int(n or 0)
    except Exception:
        return str(n)
    ones_m = ["", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять",
              "десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать",
              "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать"]
    ones_f = ["", "одна", "две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять",
              "десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать",
              "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать"]
    tens = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят", "девяносто"]
    hundreds = ["", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот", "восемьсот", "девятьсот"]

    def under1000(x, fem=False):
        ones = ones_f if fem else ones_m
        h, r = divmod(x, 100)
        parts = []
        if h:
            parts.append(hundreds[h])
        if r < 20:
            w = ones[r]
            if w:
                parts.append(w)
        else:
            t, o = divmod(r, 10)
            parts.append(tens[t])
            if o:
                parts.append(ones[o])
        return " ".join(p for p in parts if p)

    def thousand_form(x):
        if 11 <= x % 100 <= 19:
            return "тысяч"
        if x % 10 == 1:
            return "тысяча"
        if 2 <= x % 10 <= 4:
            return "тысячи"
        return "тысяч"

    if n == 0:
        return "ноль"
    parts = []
    th, rest = divmod(n, 1000)
    if th:
        parts.append(under1000(th, fem=True))
        parts.append(thousand_form(th))
    if rest:
        parts.append(under1000(rest, fem=False))
    elif not parts:
        parts.append("ноль")
    s = " ".join(parts).strip()
    return s[:1].upper() + s[1:] if s else str(n)


def _rub_words(n: int) -> str:
    n = _fmt_money_int(n)
    if 11 <= n % 100 <= 19:
        rub = "рублей"
    elif n % 10 == 1:
        rub = "рубль"
    elif 2 <= n % 10 <= 4:
        rub = "рубля"
    else:
        rub = "рублей"
    return f"{_num_to_words_ru(n)} {rub} 00 копеек"


def _h(v) -> str:
    return html.escape(str(v if v is not None else ""), quote=True)


def _read_template_text(path: Path) -> str:
    for enc in ("utf-8", "utf-8-sig", "windows-1251", "cp1251"):
        try:
            return path.read_text(encoding=enc)
        except Exception:
            pass
    return path.read_text(encoding="utf-8", errors="replace")


def _detect_encoding(path: Path) -> str:
    for enc in ("utf-8", "utf-8-sig", "windows-1251", "cp1251"):
        try:
            path.read_text(encoding=enc)
            return enc
        except Exception:
            pass
    return "utf-8"


def _write_template_text(path: Path, text: str, enc: str) -> None:
    try:
        path.write_text(text, encoding=enc, errors="replace")
    except Exception:
        path.write_text(text, encoding="utf-8", errors="replace")


def build_context(b: dict, order_type: str = "regular") -> dict:
    work_items = b.get("work_items") or []
    part_items = b.get("part_line_items") or b.get("parts_items") or []
    vehicle = b.get("vehicle_type") or "—"
    if b.get("vehicle_model"):
        vehicle = f"{vehicle} ({b.get('vehicle_model')})"
    mileage = f"{b.get('mileage')} км" if b.get("mileage") else "—"
    ws = _fmt_money_int(b.get("price_service") or 0)
    ps = _fmt_money_int(b.get("price_parts") or 0)
    gt = ws + ps

    open_d = _fmt_date_dmy(b.get("work_order_open_date")) or _fmt_date_dmy(b.get("booking_date")) or datetime.now().strftime("%d.%m.%Y")
    close_d = _fmt_date_dmy(b.get("work_order_close_date"))
    if not close_d and str(b.get("status")) == "completed":
        close_d = _fmt_date_dmy((b.get("completed_at") or "")[:10]) or datetime.now().strftime("%d.%m.%Y")

    vin = (b.get("vin") or ((b.get("cfmoto_info") or {}).get("vin") if isinstance(b.get("cfmoto_info"), dict) else "") or "").strip() or "—"
    engine_no = (b.get("engine_no") or ((b.get("cfmoto_info") or {}).get("engine_no") if isinstance(b.get("cfmoto_info"), dict) else "") or "").strip() or "—"
    payment_form = (b.get("payment_form") or "").strip() or "—"

    works_lines, parts_lines = [], []
    for i, w in enumerate(work_items, 1):
        nh = float(w.get("norm_hours") or 0)
        hr = _fmt_money_int(w.get("hour_rate") or 0)
        pr = _fmt_money_int(w.get("price") or 0)
        works_lines.append(f"{i}. {w.get('name') or '—'} — {_fmt_num_plain(nh)} н/ч × {hr} ₽ = {pr} ₽")
    for i, p in enumerate(part_items, 1):
        qty = _fmt_money_int(p.get("qty") or 1)
        price = _fmt_money_int(p.get("price") or 0)
        name = p.get("name") or "—"
        art = (p.get("article") or "").strip()
        parts_lines.append(f"{i}. {art} {name} — {qty} шт × {price} ₽ = {qty * price} ₽".strip())

    return {
        "order_no": str(b.get("id") or ""),
        "booking_id": str(b.get("id") or ""),
        "order_type": _norm_type(order_type),
        "generated_at": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "generated_date": datetime.now().strftime("%d.%m.%Y"),
        "client_name": str(b.get("full_name") or "—"),
        "client_phone": str(b.get("phone") or "—"),
        "vehicle": str(vehicle),
        "vehicle_type": str(b.get("vehicle_type") or "—"),
        "vehicle_model": str(b.get("vehicle_model") or ""),
        "service_type": str(b.get("service_type") or "—"),
        "booking_date": _fmt_date_dmy(b.get("booking_date")) or str(b.get("booking_date") or "—"),
        "booking_time": str(b.get("booking_time") or "—"),
        "booking_dt": f"{_fmt_date_dmy(b.get('booking_date')) or b.get('booking_date') or ''}".strip() or "—",
        "master_name": str(b.get("master_name") or "—"),
        "mileage": str(mileage),
        "status": str(b.get("status") or "—"),
        "vin": vin,
        "engine_no": engine_no,
        "payment_form": payment_form,
        "work_order_open_date": open_d or "—",
        "work_order_close_date": close_d or "—",
        "works_total": _fmt_money_plain(ws),
        "parts_total": _fmt_money_plain(ps),
        "grand_total": _fmt_money_plain(gt),
        "works_sum_num": _fmt_money_num(ws),
        "parts_sum_num": _fmt_money_num(ps),
        "grand_sum_num": _fmt_money_num(gt),
        "works_sum_words": _rub_words(ws),
        "parts_sum_words": _rub_words(ps),
        "grand_sum_words": _rub_words(gt),
        "grand_sum_words_short": _num_to_words_ru(gt).lower(),
        "comment": str(b.get("comment") or "—"),
        "manager_comment": str(b.get("manager_comment") or "—"),
        "works_list": "\n".join(works_lines) if works_lines else "—",
        "parts_list": "\n".join(parts_lines) if parts_lines else "—",
        "_work_items": work_items,
        "_part_items": part_items,
        "_works_sum_int": ws,
        "_parts_sum_int": ps,
        "_grand_sum_int": gt,
    }


def _extract_rows(table_html: str):
    return list(re.finditer(r"<tr\b.*?</tr>", table_html, re.S | re.I))


def _row_text(row_html: str) -> str:
    t = re.sub(r"<[^>]+>", " ", row_html)
    t = html.unescape(t)
    return re.sub(r"\s+", " ", t).strip().lower()


def _get_cells(row_html: str):
    return list(re.finditer(r"<t[dh]\b[^>]*>.*?</t[dh]>", row_html, re.S | re.I))


def _set_cell_text(cell_html: str, value: str) -> str:
    hv = _h(value) if value not in (None, "") else ""
    if hv == "":
        hv = "&nbsp;" if "&nbsp;" in cell_html else ""
    m = re.search(r"(<p\b[^>]*>)(.*?)(</p>)", cell_html, re.S | re.I)
    if m:
        inner = m.group(2)
        replaced = False

        def repl(mm):
            nonlocal replaced
            if not replaced:
                replaced = True
                return ">" + (hv or "") + "<"
            txt = mm.group(1)
            if txt.replace("\xa0", " ").strip() == "":
                return mm.group(0)
            return "><"

        inner2 = re.sub(r">([^<]*)<", repl, inner)
        if not replaced:
            inner2 = hv or ""
        return cell_html[:m.start()] + m.group(1) + inner2 + m.group(3) + cell_html[m.end():]
    return re.sub(r"(<t[dh]\b[^>]*>)(.*?)(</t[dh]>)", lambda mm: mm.group(1) + (hv or "&nbsp;") + mm.group(3), cell_html, count=1, flags=re.S | re.I)


def _rebuild_row(tpl_row: str, values: list[str]) -> str:
    cells = _get_cells(tpl_row)
    if not cells:
        return tpl_row
    out = tpl_row
    for idx in reversed(range(len(cells))):
        current = _get_cells(out)
        if idx >= len(current):
            continue
        c = current[idx]
        val = values[idx] if idx < len(values) else ""
        out = out[:c.start()] + _set_cell_text(c.group(0), val) + out[c.end():]
    return out


def _copy_assets(tpl_path: Path) -> None:
    stem = tpl_path.stem
    src = tpl_path.parent / f"{stem}.files"
    if src.exists() and src.is_dir():
        dst = OUTPUT_DIR / f"{stem}.files"
        try:
            if not dst.exists():
                shutil.copytree(src, dst)
        except Exception:
            logger.exception("[work_orders] failed to copy template assets")


def _replace_first(pattern: str, repl, text: str, flags=re.S | re.I) -> str:
    return re.sub(pattern, repl, text, count=1, flags=flags)


def _fill_zn_style(text: str, ctx: dict, order_type: str) -> str:
    is_warranty = _norm_type(order_type) == "warranty"
    title = "Заказ-наряд по гарантии" if is_warranty else "Заказ-наряд"

    text = _replace_first(
        r"(Заказ-наряд(?:\s*по\s*гарантии)?\s*№\s*)([^<]*?)(?=<)",
        lambda m: f"{title} № {ctx['order_no']} от {ctx.get('work_order_open_date') or ctx.get('booking_date') or ctx.get('generated_date')}",
        text,
    )

    client_line = ctx.get("client_name") or "—"
    phone = (ctx.get("client_phone") or "").strip()
    if phone and phone not in ("—", "-"):
        client_line = f"{client_line}, тел.: {phone}"
    text = _replace_first(
        r'(>Заказчик:</TD>\s*<TD[^>]*COLSPAN=\d+[^>]*>)(.*?)(</TD>)',
        lambda m: m.group(1) + _h(client_line) + m.group(3),
        text,
    )

    text = _replace_first(
        r'(Марка,\s*модель:\s*)([^<]*?)(?=<)',
        lambda m: m.group(1) + _h(ctx.get("vehicle") or "—"),
        text,
    )
    text = _replace_first(
        r'(Дата\s*начала\s*ремонта:\s*)([^<]*?)(?=<)',
        lambda m: m.group(1) + _h(ctx.get("work_order_open_date") or "—"),
        text,
    )
    text = _replace_first(
        r'(Дата\s*окончания\s*ремонта:\s*)([^<]*?)(?=<)',
        lambda m: m.group(1) + _h(ctx.get("work_order_close_date") or "—"),
        text,
    )

    # Works table
    for tm in list(re.finditer(r"(<table\b.*?>)(.*?)(</table>)", text, re.S | re.I)):
        tbody = tm.group(2)
        low = _row_text(tbody)
        if "наименование работ" not in low or "запасные части" in low:
            continue
        rows = _extract_rows(tbody)
        if len(rows) < 3:
            continue
        header_idx = None
        data_idx = None
        for i, r in enumerate(rows):
            rt = _row_text(r.group(0))
            if header_idx is None and "наименование работ" in rt and "кол-во" in rt:
                header_idx = i
            if header_idx is not None and i > header_idx and data_idx is None:
                if "итого" not in rt and "наименование работ" not in rt:
                    data_idx = i
        if header_idx is None or data_idx is None:
            continue
        proto = rows[data_idx].group(0)
        items = ctx.get("_work_items") or []
        new_rows_html = [r.group(0) for r in rows[:header_idx + 1]]
        if not items:
            new_rows_html.append(_rebuild_row(proto, ["—", "", "", "", ""]))
        else:
            for w in items:
                nh = float(w.get("norm_hours") or 0)
                hr = _fmt_money_int(w.get("hour_rate") or 0)
                pr = _fmt_money_int(w.get("price") or 0)
                if pr <= 0 and nh > 0 and hr > 0:
                    pr = int(round(nh * hr))
                nh_s = _fmt_num_plain(nh) if nh else ""
                hr_s = (_fmt_money_num(hr) + ",00") if hr else ""
                pr_s = (_fmt_money_num(pr) + ",00") if pr else ""
                unit = "н/час" if (nh_s or hr_s or pr_s) else ""
                new_rows_html.append(_rebuild_row(proto, [str(w.get("name") or "—"), nh_s, unit, hr_s, pr_s]))
        for r in rows[data_idx + 1:]:
            rt = _row_text(r.group(0))
            if "итого сумма" in rt:
                new_rows_html.append(_replace_first(
                    r'(Итого\s*сумма:\s*</TD>\s*<TD[^>]*COLSPAN=\d+[^>]*>)(.*?)(</TD>)',
                    lambda m: m.group(1) + _fmt_money_num(ctx.get("_works_sum_int", 0)) + ",00" + m.group(3),
                    r.group(0),
                ))
                continue
            if re.search(r'R11C0|R17C0', r.group(0)) and "итого" not in rt and "наименование" not in rt:
                continue
            new_rows_html.append(r.group(0))
        text = text[:tm.start(2)] + "".join(new_rows_html) + text[tm.end(2):]
        break

    # Parts table
    for tm in list(re.finditer(r"(<table\b.*?>)(.*?)(</table>)", text, re.S | re.I)):
        tbody = tm.group(2)
        low = _row_text(tbody)
        if "запасные части и материалы" not in low:
            continue
        rows = _extract_rows(tbody)
        if len(rows) < 3:
            continue
        header_idx = None
        data_idx = None
        for i, r in enumerate(rows):
            rt = _row_text(r.group(0))
            if header_idx is None and "запасные части" in rt and "кол-во" in rt:
                header_idx = i
            if header_idx is not None and i > header_idx and data_idx is None:
                if "итого" not in rt and "запасные части" not in rt:
                    data_idx = i
        if header_idx is None or data_idx is None:
            continue
        proto = rows[data_idx].group(0)
        items = ctx.get("_part_items") or []
        new_rows_html = [r.group(0) for r in rows[:header_idx + 1]]
        if not items:
            new_rows_html.append(_rebuild_row(proto, ["—", "", "", "", ""]))
        else:
            for p in items:
                qty = _fmt_money_int(p.get("qty") or 1)
                price = _fmt_money_int(p.get("price") or 0)
                ssum = qty * price
                name = str(p.get("name") or "—")
                art = str(p.get("article") or "").strip()
                if art and art not in name:
                    name = f"{name} ({art})" if name != "—" else art
                new_rows_html.append(_rebuild_row(proto, [name, str(qty), "шт", _fmt_money_num(price) + ",00", _fmt_money_num(ssum) + ",00"]))
        for r in rows[data_idx + 1:]:
            rt = _row_text(r.group(0))
            if "итого сумма" in rt:
                new_rows_html.append(_replace_first(
                    r'(Итого\s*сумма:\s*</TD>\s*<TD[^>]*COLSPAN=\d+[^>]*>)(.*?)(</TD>)',
                    lambda m: m.group(1) + _fmt_money_num(ctx.get("_parts_sum_int", 0)) + ",00" + m.group(3),
                    r.group(0),
                ))
                continue
            if re.search(r'R11C0|R17C0', r.group(0)) and "итого" not in rt and "запасные части" not in rt:
                continue
            new_rows_html.append(r.group(0))
        text = text[:tm.start(2)] + "".join(new_rows_html) + text[tm.end(2):]
        break

    ws = _fmt_money_num(ctx.get("_works_sum_int", 0)) + ",00"
    ps = _fmt_money_num(ctx.get("_parts_sum_int", 0)) + ",00"
    gt = _fmt_money_int(ctx.get("_grand_sum_int", 0))
    gt_s = _fmt_money_num(gt) + ",00"
    vat = round(gt * 22 / 122, 2) if gt else 0.0
    vat_s = f"{vat:,.2f}".replace(",", "X").replace(".", ",").replace("X", "\u00A0")
    text = _replace_first(r'(Общая\s*стоимость\s*ремонтных\s*работ:\s*</TD>\s*<TD[^>]*COLSPAN=\d+[^>]*>)(.*?)(</TD>)', lambda m: m.group(1) + ws + m.group(3), text)
    text = _replace_first(r'(Общая\s*стоимость\s*запасных\s*частей:\s*</TD>\s*<TD[^>]*COLSPAN=\d+[^>]*>)(.*?)(</TD>)', lambda m: m.group(1) + ps + m.group(3), text)
    text = _replace_first(r'(НДС:\s*</TD>\s*<TD[^>]*COLSPAN=\d+[^>]*>)(.*?)(</TD>)', lambda m: m.group(1) + vat_s + m.group(3), text)
    text = _replace_first(r'(Общая\s*стоимость\s*ремонта\s*с\s*НДС:\s*</TD>\s*<TD[^>]*COLSPAN=\d+[^>]*>)(.*?)(</TD>)', lambda m: m.group(1) + gt_s + m.group(3), text)
    text = _replace_first(r'(Всего\s*оказано\s*услуг\s*на\s*сумму\s*)([^<]*?)(?=<)', lambda m: m.group(1) + f"{_fmt_money_num(gt)} руб.", text)
    words = _rub_words(gt)
    text = _replace_first(
        r'(Всего\s*оказано\s*услуг\s*на\s*сумму[\s\S]*?</TR>\s*<TR[^>]*>\s*<TD[^>]*COLSPAN=\d+[^>]*>)(.*?)(</TD>)',
        lambda m: m.group(1) + _h(words) + m.group(3),
        text,
    )

    extra = []
    if ctx.get("vin") and ctx.get("vin") != "—":
        extra.append(f"VIN: {ctx['vin']}")
    if ctx.get("engine_no") and ctx.get("engine_no") != "—":
        extra.append(f"№ двигателя: {ctx['engine_no']}")
    if ctx.get("payment_form") and ctx.get("payment_form") != "—":
        extra.append(f"Форма оплаты: {ctx['payment_form']}")
    if extra and "VIN:" not in text and "№ двигателя:" not in text:
        extra_s = "; ".join(extra)
        text = _replace_first(
            r'(Гос\.номер:\s*)([^<]*?)(?=<)',
            lambda m: m.group(1) + _h((m.group(2).replace('_', '').strip() + ('; ' if m.group(2).replace('_', '').strip() else '') + extra_s).strip()),
            text,
        )

    for k, v in ctx.items():
        if k.startswith("_"):
            continue
        sv = _h(v)
        text = text.replace("{{" + k + "}}", sv).replace("{{ " + k + " }}", sv)
    return text


def _generate_from_html(bid: int, b: dict, order_type: str) -> Path | None:
    _ensure_dirs()
    t = _norm_type(order_type)
    tpl = _html_template_path(t)
    if not tpl:
        return None
    enc = _detect_encoding(tpl)
    ctx = build_context(b, t)
    _copy_assets(tpl)
    text = _read_template_text(tpl)
    try:
        text = _fill_zn_style(text, ctx, t)
    except Exception:
        logger.exception(f"[work_orders] html fill failed bid={bid}")
    out_path = OUTPUT_DIR / f"work_order_{t}_{int(bid)}.doc"
    _write_template_text(out_path, text, enc)
    if t == "regular":
        try:
            _write_template_text(OUTPUT_DIR / f"work_order_{int(bid)}.doc", text, enc)
        except Exception:
            pass
    return out_path


def generate_work_order(bid: int, force: bool = False, order_type: str = "regular") -> Path | None:
    b = bookings_api.get_booking_full(int(bid))
    if not b:
        return None
    t = _norm_type(order_type)
    path = _generate_from_html(bid, b, t)
    if path and path.exists():
        return path
    _ensure_dirs()
    out_path = OUTPUT_DIR / f"work_order_{t}_{int(bid)}.docx"
    try:
        from docx import Document
        ctx = build_context(b, t)
        doc = Document()
        title = "Заказ-наряд по гарантии" if t == "warranty" else "Заказ-наряд"
        doc.add_heading(f"{title} №{ctx['order_no']}", 0)
        for label, key in [
            ("Клиент", "client_name"), ("Телефон", "client_phone"), ("Техника", "vehicle"),
            ("VIN", "vin"), ("№ двигателя", "engine_no"), ("Форма оплаты", "payment_form"),
            ("Дата открытия ЗН", "work_order_open_date"), ("Дата закрытия ЗН", "work_order_close_date"),
            ("Пробег", "mileage"), ("Мастер", "master_name"),
            ("Работы", "works_total"), ("Запчасти", "parts_total"), ("Итого", "grand_total"),
        ]:
            doc.add_paragraph(f"{label}: {ctx.get(key,'')}")
        doc.add_paragraph("Работы:")
        for i, w in enumerate(ctx.get("_work_items") or [], 1):
            doc.add_paragraph(f"{i}. {w.get('name','')} — {w.get('norm_hours',0)} н/ч × {w.get('hour_rate',0)} ₽ = {w.get('price',0)} ₽")
        doc.add_paragraph("Запчасти:")
        for i, p in enumerate(ctx.get("_part_items") or [], 1):
            doc.add_paragraph(f"{i}. {p.get('article','')} {p.get('name','')} — {p.get('qty',1)} × {p.get('price',0)} ₽")
        doc.save(str(out_path))
        return out_path
    except Exception:
        logger.exception(f"[work_orders] default generate failed bid={bid}")
        return None


def get_work_order_path(bid: int, regenerate: bool = False, order_type: str = "regular") -> Path | None:
    t = _norm_type(order_type)
    if regenerate:
        path = generate_work_order(bid, force=True, order_type=t)
    else:
        path = work_order_path(bid, t)
        if not path.exists():
            path = generate_work_order(bid, force=True, order_type=t)
    if not path or not Path(path).exists():
        return None
    return Path(path)


def ensure_work_order(bid: int, order_type: str = "regular") -> Path | None:
    return generate_work_order(bid, force=True, order_type=order_type)
