"""Экспорт данных в Excel (xlsx)."""
import logging
from datetime import date, datetime
from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.utils import get_column_letter
from db.connection import _c, STATUS_LABELS

logger = logging.getLogger(__name__)

HEADER_FILL = PatternFill("solid", fgColor="2E86DE")
HEADER_FONT = Font(bold=True, color="FFFFFF")
HEADER_ALIGN = Alignment(horizontal="center", vertical="center")


def _style_header(ws, headers):
    for col_num, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_num, value=header)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = HEADER_ALIGN


def _autosize(ws):
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            if cell.value is not None:
                max_len = max(max_len, len(str(cell.value)))
        ws.column_dimensions[col_letter].width = min(max_len + 2, 40)


def export_bookings(d_from: date, d_to: date) -> BytesIO:
    rows = _c().execute("""
        SELECT id, booking_date, booking_time, full_name, phone, vehicle_type,
               service_type, status, comment, manager_comment, master_name,
               mileage, work_done, parts_used, completed_at
        FROM bookings
        WHERE booking_date BETWEEN ? AND ?
        ORDER BY booking_date, booking_time
    """, (d_from.isoformat(), d_to.isoformat())).fetchall()

    wb = Workbook()
    ws = wb.active
    ws.title = "Записи"
    headers = ["ID", "Дата", "Время", "Клиент", "Телефон", "Техника", "Услуга",
               "Статус", "Комментарий", "Примечание", "Мастер",
               "Пробег", "Работы", "Запчасти", "Завершено"]
    _style_header(ws, headers)
    for i, r in enumerate(rows, 2):
        ws.cell(row=i, column=1, value=r["id"])
        ws.cell(row=i, column=2, value=r["booking_date"])
        ws.cell(row=i, column=3, value=r["booking_time"])
        ws.cell(row=i, column=4, value=r["full_name"])
        ws.cell(row=i, column=5, value=r["phone"])
        ws.cell(row=i, column=6, value=r["vehicle_type"])
        ws.cell(row=i, column=7, value=r["service_type"])
        ws.cell(row=i, column=8, value=STATUS_LABELS.get(r["status"], r["status"]))
        ws.cell(row=i, column=9, value=r["comment"])
        ws.cell(row=i, column=10, value=r["manager_comment"])
        ws.cell(row=i, column=11, value=r["master_name"])
        ws.cell(row=i, column=12, value=r["mileage"])
        ws.cell(row=i, column=13, value=r["work_done"])
        ws.cell(row=i, column=14, value=r["parts_used"])
        ca = r["completed_at"]
        if ca:
            try:
                ws.cell(row=i, column=15, value=datetime.fromisoformat(ca).strftime("%d.%m.%Y %H:%M"))
            except Exception:
                ws.cell(row=i, column=15, value=ca)
    _autosize(ws)

    ws2 = wb.create_sheet("Сводка")
    _style_header(ws2, ["Показатель", "Значение"])
    total = len(rows)
    completed = sum(1 for r in rows if r["status"] == "completed")
    cancelled = sum(1 for r in rows if r["status"] == "cancelled")
    ws2.cell(row=2, column=1, value="Период")
    ws2.cell(row=2, column=2, value=f"{d_from.strftime('%d.%m.%Y')} – {d_to.strftime('%d.%m.%Y')}")
    ws2.cell(row=3, column=1, value="Всего записей")
    ws2.cell(row=3, column=2, value=total)
    ws2.cell(row=4, column=1, value="Завершено")
    ws2.cell(row=4, column=2, value=completed)
    ws2.cell(row=5, column=1, value="Отменено")
    ws2.cell(row=5, column=2, value=cancelled)
    _autosize(ws2)

    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    return bio


def export_clients() -> BytesIO:
    rows = _c().execute("""
        SELECT phone, full_name, vehicle_type, preferred_vehicle, created_at
        FROM clients ORDER BY full_name
    """).fetchall()

    wb = Workbook()
    ws = wb.active
    ws.title = "Клиенты"
    _style_header(ws, ["Телефон", "ФИО", "Техника", "Предпочтение", "Создан"])
    for i, r in enumerate(rows, 2):
        ws.cell(row=i, column=1, value=r["phone"])
        ws.cell(row=i, column=2, value=r["full_name"])
        ws.cell(row=i, column=3, value=r["vehicle_type"])
        ws.cell(row=i, column=4, value=r["preferred_vehicle"])
        ws.cell(row=i, column=5, value=r["created_at"])
    _autosize(ws)

    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    return bio


def export_masters_performance(days: int = 30) -> BytesIO:
    """Новый экспорт: эффективность мастеров."""
    from db.analytics import stats_master_performance
    rows = stats_master_performance(days=days)
    wb = Workbook()
    ws = wb.active
    ws.title = f"Мастера {days}д"
    _style_header(ws, ["Мастер", "user_id", "Активен", "Всего", "Завершено", "Отменено", "Выручка", "Ср. чек", "Загрузка %"])
    for i, m in enumerate(rows, 2):
        ws.cell(row=i, column=1, value=m["name"])
        ws.cell(row=i, column=2, value=m["user_id"])
        ws.cell(row=i, column=3, value="Да" if m["is_active"] else "Нет")
        ws.cell(row=i, column=4, value=m["total_cnt"])
        ws.cell(row=i, column=5, value=m["completed_cnt"])
        ws.cell(row=i, column=6, value=m["cancelled_cnt"])
        ws.cell(row=i, column=7, value=m["revenue"])
        ws.cell(row=i, column=8, value=m["avg_check"])
        ws.cell(row=i, column=9, value=m["utilization"])
    _autosize(ws)
    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    return bio