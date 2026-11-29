# Шаблоны заказ-нарядов

## Как добавить свой шаблон

1. Подготовьте HTML-шаблон (рекомендуется) или DOCX.
2. Положите файл в папку `templates_docs/` со следующим именем:
   - Обычный заказ-наряд: `work_order_template_regular.htm` (или `.html`)
   - Гарантийный: `work_order_template_warranty.htm` (или `.html`)
   - DOCX-варианты: `work_order_template_regular.docx`, `work_order_template_warranty.docx`
   - Старое имя `work_order_template.htm`/`.html`/`.docx` тоже поддерживается для обычного заказ-наряда.
3. Используйте плейсхолдеры `{{имя}}` — система подставит данные из карточки записи.

## Доступные плейсхолдеры

- `{{order_no}}`, `{{booking_id}}`, `{{generated_at}}`, `{{generated_date}}`
- `{{client_name}}`, `{{client_phone}}`
- `{{vehicle}}`, `{{vehicle_type}}`, `{{vehicle_model}}`
- `{{service_type}}`, `{{booking_date}}`, `{{booking_time}}`, `{{booking_dt}}`
- `{{master_name}}`, `{{mileage}}`, `{{status}}`
- `{{vin}}`, `{{engine_no}}`, `{{payment_form}}`
- `{{work_order_open_date}}`, `{{work_order_close_date}}`
- `{{works_total}}`, `{{parts_total}}`, `{{grand_total}}` (с «₽»)
- `{{works_sum_num}}`, `{{parts_sum_num}}`, `{{grand_sum_num}}` (числа с пробелами)
- `{{works_sum_words}}`, `{{parts_sum_words}}`, `{{grand_sum_words}}`, `{{grand_sum_words_short}}`
- `{{comment}}`, `{{manager_comment}}`
- `{{works_list}}` — текстовый список работ
- `{{parts_list}}` — текстовый список запчастей
- `{{works_rows}}` — готовые `<tr>` для таблицы работ
- `{{parts_rows}}` — готовые `<tr>` для таблицы запчастей

## Важно

- Заказ-наряд генерируется **всегда заново** из актуальных данных карточки записи при каждом формировании — кэш не используется.
- Если шаблон отсутствует или повреждён, используется встроенный шаблон по умолчанию.
- HTML-шаблоны должны быть в кодировке UTF-8.
- Не удаляйте папку `templates_docs/` — она создаётся автоматически.
- Готовые заказ-наряды сохраняются в `data/work_orders/`.
