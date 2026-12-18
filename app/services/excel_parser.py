import io
from datetime import datetime
from typing import Dict, List, Optional
import openpyxl
from app.services.erlang import calculate_agents, get_source_date

def parse_date_cell(val) -> Optional[datetime]:
    if isinstance(val, datetime):
        return val
    if isinstance(val, str):
        for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(val.strip()[:10], fmt)
            except ValueError:
                continue
    return None

def build_forecast_tables(
    file_bytes: bytes,
    target_date_str: str,
    aht: int,
    target_sl: float,
    target_time: int,
) -> List[dict]:
    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
    sheet = wb.active

    history: Dict[str, List[float]] = {}

    for row in sheet.iter_rows(min_row=2, values_only=True):
        if not row or not row[0]:
            continue
        dt = parse_date_cell(row[0])
        if not dt:
            continue
        date_key = dt.strftime("%Y-%m-%d")
        calls_24h = []
        for h in range(1, 25):
            val = row[h] if h < len(row) and row[h] is not None else 0
            try:
                calls_24h.append(float(val))
            except (ValueError, TypeError):
                calls_24h.append(0.0)
        history[date_key] = calls_24h

    target_dt = datetime.strptime(target_date_str, "%Y-%m-%d")
    source_dt = get_source_date(target_dt)
    source_key = source_dt.strftime("%Y-%m-%d")

    if source_key not in history:
        if not history:
            raise ValueError("В файле не найдены корректные строки с датами и часами (24 колонки).")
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