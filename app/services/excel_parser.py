import json
from datetime import datetime, timedelta
from typing import Any, Dict, List
from sqlalchemy.orm import Session

from app.services.erlang import calculate_operators


HOURS_LABELS = [f"{h:02d}:00" for h in range(24)]


def _get_settings(db: Session) -> Dict[str, float]:
    defaults = {
        "call_aht": 240.0,
        "chat_aht": 360.0,
        "target_sl": 0.80,
        "target_time": 20.0,
        "shrinkage": 0.15,
    }
    try:
        from app.database import Settings
        row = db.query(Settings).first()
        if row:
            for key in defaults:
                if hasattr(row, key) and getattr(row, key) is not None:
                    val = float(getattr(row, key))
                    if key in ("target_sl", "shrinkage") and val > 1:
                        val = val / 100.0
                    defaults[key] = val
    except Exception:
        pass
    return defaults


def _resolve_reference_date(forecast_dt: datetime) -> datetime:
    wd = forecast_dt.weekday()
    if wd in (1, 2, 3, 4):
        return forecast_dt - timedelta(days=1)
    if wd == 0:
        return forecast_dt - timedelta(days=3)
    return forecast_dt - timedelta(days=7)


def _calc_plan_row(hourly_counts: List[int], aht: float, settings: Dict[str, float]) -> List[int]:
    plan: List[int] = list()
    for count in hourly_counts:
        if count <= 0:
            plan.append(0)
            continue
        try:
            ops = calculate_operators(
                calls=count,
                aht=aht,
                target_sl=settings["target_sl"],
                target_time=settings["target_time"],
                shrinkage=settings["shrinkage"],
            )
            plan.append(int(ops))
        except TypeError:
            ops = calculate_operators(count, aht)
            plan.append(int(ops))
    return plan


def build_forecast_tables(data: Dict[str, Any], forecast_date_str: str, db: Session) -> List[Dict[str, Any]]:
    forecast_dt = datetime.strptime(forecast_date_str, "%Y-%m-%d")
    ref_dt = _resolve_reference_date(forecast_dt)
    short_forecast = forecast_dt.strftime("%d.%m")
    short_ref = ref_dt.strftime("%d.%m")

    settings = _get_settings(db)
    files = data.get("files") or list()
    if not isinstance(files, list) or len(files) == 0:
        raise ValueError("Список файлов пуст.")

    tables: List[Dict[str, Any]] = list()
    call_lines_processed: List[Dict[str, Any]] = list()

    for item in files:
        if isinstance(item, str):
            item = json.loads(item)
        if not isinstance(item, dict):
            continue

        file_type = item.get("type")
        group_name = item.get("group_name") or item.get("file_name") or "Линия"

        if file_type == "chats":
            by_date = item.get("by_date") or dict()
            hourly = by_date.get(forecast_date_str)
            if not hourly:
                available = ", ".join(sorted(by_date.keys())) or "нет дат"
                raise ValueError(
                    f"В файле чатов за дату {short_forecast} данных нет (с учётом сдвига +1 час). "
                    f"Доступные даты в файле: {available}."
                )

            hourly_ints = [int(x) for x in hourly[:24]]
            plan_ints = _calc_plan_row(hourly_ints, settings["chat_aht"], settings)
            total_chats = sum(hourly_ints)

            tables.append({
                "title": f"Расчет потребности по нагрузке за {short_forecast} — {group_name}",
                "subtitle": f"По факту за {short_forecast} (со сдвигом +1 час) | Всего чатов: {total_chats}",
                "hours": HOURS_LABELS,
                "rows": [
                    {"label": "Чаты", "values": hourly_ints, "is_plan": False, "is_total": False},
                    {"label": "План", "values": plan_ints, "is_plan": True, "is_total": False},
                ],
            })

        elif file_type == "calls":
            days_map = item.get("days") or dict()
            ref_day_key = str(ref_dt.day)
            day_entry = days_map.get(ref_day_key) or days_map.get(ref_dt.day)

            if not day_entry or not isinstance(day_entry, dict):
                raise ValueError(
                    f'В файле "{item.get("file_name", group_name)}" на листе "Звонки" не найдены данные '
                    f"за опорный день {short_ref} (для прогноза на {short_forecast})."
                )

            raw_hours = day_entry.get("hours") or ([0] * 24)
            hourly_ints = [int(x) for x in raw_hours[:24]]
            plan_ints = _calc_plan_row(hourly_ints, settings["call_aht"], settings)
            total_calls = sum(hourly_ints)

            call_lines_processed.append({
                "name": group_name,
                "hourly": hourly_ints,
                "total": total_calls,
            })

            tables.append({
                "title": f"Расчет потребности по нагрузке за {short_forecast} — {group_name}",
                "subtitle": f"Опорный день из отчёта: {day_entry.get('label', short_ref)} ({short_ref}) | Всего звонков: {total_calls}",
                "hours": HOURS_LABELS,
                "rows": [
                    {"label": "Звонки", "values": hourly_ints, "is_plan": False, "is_total": False},
                    {"label": "План", "values": plan_ints, "is_plan": True, "is_total": False},
                ],
            })

    if len(call_lines_processed) >= 2:
        combined_hourly = [0] * 24
        summary_rows: List[Dict[str, Any]] = list()

        for line in call_lines_processed:
            summary_rows.append({
                "label": f"Звонки ({line['name']})",
                "values": line["hourly"],
                "is_plan": False,
                "is_total": False,
            })
            for h in range(24):
                combined_hourly[h] += line["hourly"][h]

        grand_total_calls = sum(combined_hourly)
        combined_plan = _calc_plan_row(combined_hourly, settings["call_aht"], settings)

        summary_rows.append({
            "label": "Всего звонков",
            "values": combined_hourly,
            "is_plan": False,
            "is_total": True,
        })
        summary_rows.append({
            "label": "План",
            "values": combined_plan,
            "is_plan": True,
            "is_total": False,
        })

        tables.append({
            "title": f"Расчет потребности по нагрузке за {short_forecast} — Общая (все линии)",
            "subtitle": f"Опорный день: {short_ref} | Общая сумма звонков по всем линиям: {grand_total_calls}",
            "hours": HOURS_LABELS,
            "rows": summary_rows,
        })

    if not tables:
        raise ValueError("Не удалось сформировать ни одной таблицы расчёта.")

    return tables