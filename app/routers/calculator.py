import json
from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.excel_parser import build_forecast_tables

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def get_current_user(request: Request):
    return request.session.get("user")


@router.get("/calculator", response_class=HTMLResponse)
async def calculator_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    return templates.TemplateResponse(
        "calculator.html",
        {
            "request": request,
            "user": user,
            "forecast_date": "",
            "tables": None,
            "error": None,
        },
    )


@router.post("/calculator", response_class=HTMLResponse)
async def calculate_shifts(
    request: Request,
    forecast_date: str = Form(""),
    parsed_payload: str = Form(""),
    db: Session = Depends(get_db),
):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    try:
        if not parsed_payload or not parsed_payload.strip():
            raise ValueError("Не переданы данные файлов. Выберите файлы и нажмите «Рассчитать».")

        data = json.loads(parsed_payload)
        # Защита от двойного json.dumps на фронтенде (исправляет 'str' object has no attribute 'get')
        if isinstance(data, str):
            data = json.loads(data)

        if isinstance(data, list):
            data = {"forecast_date": forecast_date, "files": data}

        if not isinstance(data, dict):
            raise ValueError("Некорректный формат переданных данных.")

        target_date = (data.get("forecast_date") or forecast_date or "").strip()
        if not target_date:
            raise ValueError("Не указана дата прогноза.")

        tables = build_forecast_tables(data=data, forecast_date_str=target_date, db=db)

        return templates.TemplateResponse(
            "calculator.html",
            {
                "request": request,
                "user": user,
                "forecast_date": target_date,
                "tables": tables,
                "error": None,
            },
        )
    except Exception as exc:
        return templates.TemplateResponse(
            "calculator.html",
            {
                "request": request,
                "user": user,
                "forecast_date": forecast_date,
                "tables": None,
                "error": f"Ошибка обработки данных: {exc}",
            },
        )