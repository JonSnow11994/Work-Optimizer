from datetime import date, datetime
from typing import List

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.database import get_settings
from app.routers.auth import require_user
from app.services.erlang import calculate_agents
from app.services.excel_parser import parse_excel_file

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


@router.get("/", response_class=HTMLResponse)
async def calculator_page(request: Request, user: dict = Depends(require_user)):
    return templates.TemplateResponse(
        "calculator.html",
        {
            "request": request,
            "user": user,
            "today": date.today().isoformat(),
        },
    )


@router.post("/calculate", response_class=HTMLResponse)
async def calculate_post(
    request: Request,
    files: List[UploadFile] = File(...),
    target_date: str = Form(...),
    user: dict = Depends(require_user),
):
    settings = get_settings()
    parsed_date = datetime.strptime(target_date, "%Y-%m-%d").date()

    channels_results = []
    total_hourly_agents = {h: 0 for h in range(24)}
    total_hourly_calls = {h: 0 for h in range(24)}
    errors = []

    for upload in files:
        if not upload.filename:
            continue
        if not upload.filename.lower().endswith((".xlsx", ".csv")):
            errors.append(f"Файл «{upload.filename}»: поддерживаются только .xlsx и .csv.")
            continue

        try:
            content = await upload.read()
            data = parse_excel_file(
                file_bytes=content,
                filename=upload.filename,
                target_date=parsed_date,
                default_aht=settings["aht"],
            )

            channel_aht = data.get("aht", settings["aht"])
            hourly_rows = []
            for h in range(24):
                calls = data["hourly_calls"].get(h, 0)
                agents = calculate_agents(
                    calls=calls,
                    aht=channel_aht,
                    target_sl=settings["target_sl"],
                    target_time=settings["target_time"],
                )
                hourly_rows.append(
                    {
                        "hour": f"{h:02d}:00",
                        "calls": calls,
                        "agents": agents,
                    }
                )
                total_hourly_agents[h] += agents
                total_hourly_calls[h] += calls

            channels_results.append(
                {
                    "filename": upload.filename,
                    "group_name": data["group_name"],
                    "source_date": data["source_date"],
                    "aht": channel_aht,
                    "rows": hourly_rows,
                }
            )
        except Exception as e:
            errors.append(f"Файл «{upload.filename}»: {str(e)}")

    summary_rows = [
        {
            "hour": f"{h:02d}:00",
            "calls": total_hourly_calls[h],
            "agents": total_hourly_agents[h],
        }
        for h in range(24)
    ]

    return templates.TemplateResponse(
        "calculator.html",
        {
            "request": request,
            "user": user,
            "today": target_date,
            "target_date_formatted": parsed_date.strftime("%d.%m.%Y"),
            "channels": channels_results,
            "summary": summary_rows if channels_results else None,
            "errors": errors,
            "settings": settings,
        },
    )
