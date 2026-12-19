import calendar
import io
import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
import pandas as pd

from app.services.erlang import calculate_agents


def get_source_date(target_date: date) -> date:
    """
    Определяет базовый исторический день для прогноза:
    - Понедельник (0) -> Пятница (-3 дня)
    - Выходные (5, 6) -> Прошлая неделя (-7 дней)
    - Остальные будни -> Вчерашний день (-1 день)
    """
    weekday = target_date.weekday()
    if weekday == 0:
        return target_date - timedelta(days=3)
    elif weekday in (5, 6):
        return target_date - timedelta(days=7)
    return target_date - timedelta(days=1)


def _norm(val: Any) -> str:
    """Нормализует текст ячейки: убирает переносы строк и лишние пробелы."""
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip().lower()


def _parse_russian_duration_to_seconds(val: Any) -> Optional[float]:
    """Преобразует строку вида '21 минута 8 секунд' в секунды."""
    if pd.isna(val) or val is None:
        return None
    text = _norm(val)
    if not text:
        return None

    hours = 0
    minutes = 0
    seconds = 0

    h_match = re.search(r"(\d+)\s*час", text)
    m_match = re.search(r"(\d+)\s*минут", text)
    s_match = re.search(r"(\d+)\s*секунд", text)

    if h_match:
        hours = int(h_match.group(1))
    if m_match:
        minutes = int(m_match.group(1))
    if s_match:
        seconds = int(s_match.group(1))

    total = hours * 3600 + minutes * 60 + seconds
    return float(total) if total > 0 else None


def _parse_saby_chats_registry(
    file_bytes: bytes,
    filename: str,
    target_date: date,
    default_aht: int = 600,
    sheet_name: Optional[str] = None,
    header_row: int = 0,
) -> Dict[str, Any]:
    """
    Парсит реестр чатов Saby (.csv или .xlsx):
    1. Находит столбец 'Время переназначения в канал'.
    2. Прибавляет +1 час.
    3. Фильтрует по базовой дате (source_date).
    4. Группирует по часам (0..23) и считает средний AHT из 'Время решения'.
    """
    source_date = get_source_date(target_date)

    if filename.lower().endswith(".csv"):
        df = pd.read_csv(
            io.BytesIO(file_bytes),
            sep=None,
            engine="python",
            encoding="utf-8-sig",
            skiprows=header_row,
        )
    else:
        df = pd.read_excel(
            io.BytesIO(file_bytes),
            sheet_name=sheet_name if sheet_name is not None else 0,
            header=header_row,
        )

    col_map = {_norm(c): c for c in df.columns}

    reassign_col = None
    for norm_name, orig_name in col_map.items():
        if "переназначения в канал" in norm_name:
            reassign_col = orig_name
            break

    if reassign_col is None:
        raise ValueError(
            f"В файле '{filename}' не найден столбец 'Время переназначения в канал'."
        )

    df["dt_shifted"] = pd.to_datetime(df[reassign_col], errors="coerce") + pd.Timedelta(hours=1)
    df = df.dropna(subset=["dt_shifted"])

    df_day = df[df["dt_shifted"].dt.date == source_date].copy()

    if df_day.empty and not df.empty:
        fallback_date = df["dt_shifted"].dt.date.max()
        df_day = df[df["dt_shifted"].dt.date == fallback_date].copy()
        used_date = fallback_date
    else:
        used_date = source_date

    hourly_counts = {h: 0 for h in range(24)}
    if not df_day.empty:
        counts = df_day["dt_shifted"].dt.hour.value_counts().to_dict()
        for h, cnt in counts.items():
            hourly_counts[int(h)] = int(cnt)

    calculated_aht = default_aht
    solve_col = next(
        (orig for norm, orig in col_map.items() if "время решения" in norm),
        None,
    )
    if solve_col and not df_day.empty:
        durations = df_day[solve_col].apply(_parse_russian_duration_to_seconds).dropna()
        if not durations.empty:
            calculated_aht = int(round(durations.mean()))

    group_name = "Чаты Saby"
    struct_col = next(
        (orig for norm, orig in col_map.items() if "структура оператора" in norm),
        None,
    )
    if struct_col and not df_day.empty:
        top_struct = df_day[struct_col].dropna().mode()
        if not top_struct.empty:
            group_name = f"Чаты ({top_struct.iloc[0]})"

    return {
        "group_name": group_name,
        "source_date": used_date.strftime("%d.%m.%Y"),
        "hourly_calls": hourly_counts,
        "aht": calculated_aht,
    }


def _is_hourly_header(row_values: Tuple[Any, ...]) -> Optional[Dict[int, int]]:
    """Проверяет, является ли строка заголовком часов (0:00, 1:00 ... 23:00)."""
    hour_col_map: Dict[int, int] = {}
    for idx, val in enumerate(row_values):
        if val is None:
            continue
        text = str(val).strip()
        m = re.match(r"^(\d{1,2}):00$", text)
        if m:
            h = int(m.group(1))
            if 0 <= h <= 23:
                hour_col_map[h] = idx
    return hour_col_map if len(hour_col_map) >= 12 else None


def _parse_day_number(val: Any) -> Optional[int]:
    """Извлекает номер дня месяца из ячейки вида '01 Пн' или '18'."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        d = int(val)
        return d if 1 <= d <= 31 else None
    text = str(val).strip()
    m = re.match(r"^0?(\d{1,2})(?:\s+[А-Яа-яA-Za-z]{2})?$", text)
    if m:
        d = int(m.group(1))
        return d if 1 <= d <= 31 else None
    return None


def _parse_calls_excel(
    file_bytes: bytes,
    filename: str,
    target_date: date,
    default_aht: int = 600,
) -> Dict[str, Any]:
    """Парсит стандартную Excel-выгрузку звонков (лист 'Звонки')."""
    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
    sheet = wb["Звонки"] if "Звонки" in wb.sheetnames else wb.active

    source_date = get_source_date(target_date)
    group_name = filename.rsplit(".", 1)[0]
    header_row_idx: Optional[int] = None
    hour_col_map: Dict[int, int] = {}

    rows = list(sheet.iter_rows(values_only=True))
    wb.close()

    for r_idx, row in enumerate(rows):
        for c_idx, cell in enumerate(row):
            if cell is None:
                continue
            text = str(cell).strip()
            if "Группа" in text or "Очередь" in text or "Линия" in text:
                if c_idx + 1 < len(row) and row[c_idx + 1]:
                    group_name = str(row[c_idx + 1]).strip()
                elif ":" in text:
                    part = text.split(":", 1)[1].strip()
                    if part:
                        group_name = part

        found_map = _is_hourly_header(row)
        if found_map:
            header_row_idx = r_idx
            hour_col_map = found_map
            break

    if header_row_idx is None:
        raise ValueError(f"В файле '{filename}' не найдена таблица по часам.")

    daily_data: Dict[int, Dict[int, int]] = {}
    for row in rows[header_row_idx + 1 :]:
        day_num = None
        for cell in row[:3]:
            day_num = _parse_day_number(cell)
            if day_num is not None:
                break
        if day_num is None:
            continue

        hourly_counts = {h: 0 for h in range(24)}
        for h, col_idx in hour_col_map.items():
            if col_idx < len(row) and row[col_idx] is not None:
                try:
                    hourly_counts[h] = int(float(row[col_idx]))
                except (ValueError, TypeError):
                    hourly_counts[h] = 0
        daily_data[day_num] = hourly_counts

    if not daily_data:
        raise ValueError(f"В файле '{filename}' не найдены данные по дням.")

    chosen_day = source_date.day if source_date.day in daily_data else max(daily_data.keys())
    max_day_in_month = calendar.monthrange(source_date.year, source_date.month)[1]
    used_date = (
        source_date
        if source_date.day in daily_data
        else source_date.replace(day=min(chosen_day, max_day_in_month))
    )

    return {
        "group_name": group_name,
        "source_date": used_date.strftime("%d.%m.%Y"),
        "hourly_calls": daily_data[chosen_day],
        "aht": default_aht,
    }


def parse_excel_file(
    file_bytes: bytes,
    filename: str,
    target_date: date,
    default_aht: int = 600,
) -> Dict[str, Any]:
    """Определяет тип файла (реестр чатов Saby или сводка звонков) и парсит его."""
    if filename.lower().endswith(".csv"):
        return _parse_saby_chats_registry(file_bytes, filename, target_date, default_aht)

    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
    found_sheet: Optional[str] = None
    found_row: Optional[int] = None

    for s_name in wb.sheetnames:
        sheet = wb[s_name]
        for idx, row in enumerate(sheet.iter_rows(min_row=1, max_row=100, values_only=True)):
            if any("переназначения в канал" in _norm(cell) for cell in row):
                found_sheet = s_name
                found_row = idx
                break
        if found_sheet is not None:
            break
    wb.close()

    if found_sheet is not None and found_row is not None:
        return _parse_saby_chats_registry(
            file_bytes=file_bytes,
            filename=filename,
            target_date=target_date,
            default_aht=default_aht,
            sheet_name=found_sheet,
            header_row=found_row,
        )

    return _parse_calls_excel(file_bytes, filename, target_date, default_aht)


def build_forecast_tables(
    file_bytes: bytes,
    target_date_str: str,
    aht: int = 600,
    target_sl: float = 0.80,
    target_time: int = 20,
    filename: str = "file.xlsx",
) -> List[Dict[str, Any]]:
    """
    Вызывается из app/routers/calculator.py для каждого загруженного файла.
    Возвращает список таблиц (словарей) для рендера в calculator.html.
    """
    target_date = datetime.strptime(target_date_str, "%Y-%m-%d").date()
    parsed = parse_excel_file(
        file_bytes=file_bytes,
        filename=filename,
        target_date=target_date,
        default_aht=aht,
    )

    channel_aht = parsed.get("aht", aht)
    sl_percent = target_sl * 100.0 if target_sl <= 1.0 else target_sl

    hours_headers = [f"{h:02d}:00" for h in range(24)]
    calls_values: List[int] = list()
    agents_values: List[int] = list()

    for h in range(24):
        c = int(parsed["hourly_calls"].get(h, 0))
        ag = calculate_agents(
            calls=c,
            aht=channel_aht,
            target_sl=sl_percent,
            target_time=target_time,
        )
        calls_values.append(c)
        agents_values.append(ag)

    table_data = {
        "title": f"{parsed['group_name']} (база: {parsed['source_date']}, AHT: {channel_aht} с)",
        "group_name": parsed["group_name"],
        "source_date": parsed["source_date"],
        "filename": filename,
        "headers": hours_headers,
        "rows": [
            {"label": "Обращения", "values": calls_values},
            {"label": "Операторы", "values": agents_values},
        ],
    }

    return [table_data]

