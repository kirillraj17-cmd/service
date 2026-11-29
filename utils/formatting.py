"""Форматирование данных для отображения в чате."""
import logging
from datetime import date, datetime

logger = logging.getLogger(__name__)


def fmt_booking(b, detailed=False, show_prices=False):
    """Форматирует запись для отображения в чате."""
    from db.connection import STATUS_LABELS

    d = date.fromisoformat(b["booking_date"])
    icons = {
        "confirmed": "⏳",
        "approved": "✅",
        "in_progress": "🛠",
        "completed": "🏁",
        "cancelled": "❌",
    }
    icon = icons.get(b["status"], "📋")

    # Строка с техникой: тип + модель (если есть)
    vehicle_line = f"🚗 {b['vehicle_type']}"
    if b.get("vehicle_model"):
        vehicle_line += f" ({b['vehicle_model']})"

    text = (
        f"{icon} Запись #{b['id']}\n"
        f"📅 {d.strftime('%d.%m.%Y')} в {b['booking_time']}\n"
        f"{vehicle_line}\n"
        f"🔧 {b['service_type']}\n"
        f"📊 {STATUS_LABELS.get(b['status'], b['status'])}"
    )

    master_name = b.get("master_name") if isinstance(b, dict) else None
    if master_name:
        text += f"\n🧑‍🔧 Мастер: {master_name}"

    if b["comment"] and b["comment"] != "-":
        text += f"\n💬 {b['comment']}"

    mc = b.get("manager_comment") if isinstance(b, dict) else None
    if mc:
        text += f"\n📝 Примечание: {mc}"

    if detailed:
        if b.get("mileage"):
            text += f"\n📏 Пробег: {b['mileage']} км"
        if b.get("work_done") and b["work_done"] != "-":
            text += f"\n🛠 Работы: {b['work_done']}"
        if b.get("parts_used") and b["parts_used"] != "-":
            text += f"\n🔩 Запчасти: {b['parts_used']}"

    if show_prices:
        ps = b.get("price_service") or 0
        pp = b.get("price_parts") or 0
        if ps or pp:
            text += f"\n💰 Работы: {ps} ₽ | Запчасти: {pp} ₽ | Итого: {ps + pp} ₽"

    ca = b.get("completed_at") if isinstance(b, dict) else None
    if ca:
        try:
            dt = datetime.fromisoformat(ca)
            text += f"\n🏁 Завершено: {dt.strftime('%d.%m.%Y %H:%M')}"
        except Exception:
            pass

    return text