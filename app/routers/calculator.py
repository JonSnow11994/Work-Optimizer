import json
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from app.database import get_calc_settings
from app.services.auth_service import require_user
from app.services.erlang import calculate_agents

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


@router.get("/", response_class=HTMLResponse)
async def index(request: Request, user: dict = Depends(require_user)):
    return templates.TemplateResponse(
        request,
        "calculator.html",
        {
            "user": user,
            "tables": [],
            "error": "",
            "target_date": "",
        },
    )


@router.post("/", response_class=HTMLResponse)
async def calculate(
    request: Request,
    parsed_payload: str = Form(""),
    target_date: str = Form(""),
    user: dict = Depends(require_user),
):
    tables = []
    errors = []
    cfg = get_calc_settings()

    if not parsed_payload:
        errors.append("Не получены данные из файлов. Попробуйте выбрать файлы заново.")
    else:
        try:
            items = json.loads(parsed_payload)
            default_aht = int(cfg["aht"])
            target_sl_ratio = float(cfg["target_sl"]) / 100.0
            target_time = int(cfg["target_time"])

            for item in items:
                group_name = item.get("group_name") or "Группа"
                source_date = item.get("source_date") or ""
                hourly_calls = item.get("hourly_calls") or [0] * 24
                channel_aht = item.get("aht") if item.get("aht") else default_aht

                calls_values = [int(hourly_calls[h]) if h < len(hourly_calls) else 0 for h in range(24)]
                agents_values = [
                    calculate_agents(
                        calls=c,
                        aht=channel_aht,
                        target_sl=target_sl_ratio,
                        target_time=target_time,
                    )
                    for c in calls_values
                ]

                tables.append(
                    {
                        "title": f"{group_name} (база: {source_date}, AHT: {channel_aht} с)",
                        "rows": [
                            {"label": "Обращения", "values": calls_values, "is_plan": False},
                            {"label": "Операторы", "values": agents_values, "is_plan": True},
                        ],
                    }
                )
        except Exception as e:
            errors.append(f"Ошибка обработки данных: {str(e)}")

    return templates.TemplateResponse(
        request,
        "calculator.html",
        {
            "user": user,
            "tables": tables,
            "error": " | ".join(errors),
            "target_date": target_date,
        },
    )
