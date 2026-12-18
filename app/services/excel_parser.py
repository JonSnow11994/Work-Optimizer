import io
import re
from datetime import datetime
from typing import Dict, List, Optional
import openpyxl
from app.services.erlang import calculate_agents, get_source_date


def _find_period_year_month(row: tuple) -> Optional[tuple]:
    """Ищет дату вида YYYY-MM-DD в строке периода отчета."""
    for cell in row:
        if isinstance(cell, datetime):
            return (cell.year, cell.month)
        if isinstance(cell, str):
            match = re.search(r"(\d{4})-(\d{2})-\d{2}", cell)
            if match:
                return (int(match.group(1)), int(match.group(2)))
    return None


def _find_report_date(row: tuple) -> Optional[datetime]:
    """Ищет дату формирования отчета (например, 18.12.2026)."""
    for cell in row:
        if isinstance(cell, datetime):
            return cell
        if isinstance(cell, str):
            match = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", cell)
            if match:
                try:
                    return datetime.strptime(match.group(0), "%d.%m.%Y")
                except ValueError:
                    pass
    return None


def _is_hourly_header(row: tuple) -> bool:
    """Проверяет, является ли строка заголовком часов (0:00, 1:00, ...)."""
    if len(row) < 25:
        return False
    c1 = str(row[1]).strip() if row[1] is not None else ""
    c2 = str(row[2]).strip() if row[2] is not None else ""
    return c1.startswith("0:00") and c2.startswith("1:00")


def _parse_day_number(val) -> Optional[int]:
    """Извлекает число месяца из строки вида '1 Вт' или '18 Пт'."""
    if val is None:
        return None
    match = re.match(r"^\s*(\d{1,2})\s+[А-Яа-яЁё]{2}\s*$", str(val))
    if match:
        day = int(match.group(1))
        if 1 <= day <= 31:
            return day
    return None


def build_forecast_tables(
    file_bytes: bytes,
    target_date_str: str,
    aht: int,
    target_sl: float,
    target_time: int,
) -> List[dict]:
    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)

    # Ищем лист "Звонки" (без учета регистра и пробелов)
    sheet = None
    for name in wb.sheetnames:
        if name.strip().lower() == "звонки":
            sheet = wb[name]
            break

    if sheet is None:
        raise ValueError("В файле не найден лист 'Звонки'.")

    history: Dict[str, List[float]] = {}
    current_ym: Optional[tuple] = None
    report_dt: Optional[datetime] = None
    in_calls_block = False

    for row in sheet.iter_rows(values_only=True):
        if not row:
            continue

        # Обновляем год и месяц из шапки блока
        ym = _find_period_year_month(row)
        if ym:
            current_ym = ym
            in_calls_block = False
            continue

        # Фиксируем дату формирования отчета, чтобы отсечь будущие дни месяца
        first_cell = str(row[0]).strip().lower() if row[0] is not None else ""
        if "дата формирования" in first_cell:
            rep = _find_report_date(row)
            if rep:
                report_dt = rep
            continue

        # Ищем шапку почасовой таблицы (0:00 ... 23:00)
        if _is_hourly_header(row):
            in_calls_block = True
            continue

        # Читаем строки дней внутри первого найденного блока звонков
        if in_calls_block:
            day_num = _parse_day_number(row[0])
            if day_num is None:
                # Блок закончился (начался следующий блок "Отчет звонки по часам")
                if history:
                    break
                in_calls_block = False
                continue

            if not current_ym:
                continue

            year, month = current_ym
            try:
                row_dt = datetime(year, month, day_num)
            except ValueError:
                continue

            # Пропускаем будущие дни после даты формирования отчета (где стоят нули)
            if report_dt and row_dt.date() > report_dt.date():
                continue

            calls_24h = []
            for h in range(1, 25):
                val = row[h] if h < len(row) and row[h] is not None else 0
                try:
                    calls_24h.append(float(val))
                except (ValueError, TypeError):
                    calls_24h.append(0.0)

            date_key = row_dt.strftime("%Y-%m-%d")
            history[date_key] = calls_24h

    if not history:
        raise ValueError("На листе 'Звонки' не найдена таблица со звонками по часам.")

    target_dt = datetime.strptime(target_date_str, "%Y-%m-%d")
    source_dt = get_source_date(target_dt)
    source_key = source_dt.strftime("%Y-%m-%d")

    if source_key not in history:
        source_key = sorted(history.keys())[-1]

    base_calls = history[source_key]
    planned_agents = [
        calculate_agents(c, aht=aht, target_sl=target_sl, target_time=target_time)
        for c in base_calls
    ]

    formatted_calls = [
        int(v) if isinstance(v, float) and v.is_integer() else round(v, 1)
        for v in base_calls
    ]

    return [
        {
            "title": f"Расчет на {target_dt.strftime('%d.%m.%Y')} (база: {source_key})",
            "rows": [
                {"label": "Прогноз звонков", "values": formatted_calls, "is_plan": False},
                {"label": "План операторов (Эрланг C)", "values": planned_agents, "is_plan": True},
            ],
        }
    ]
