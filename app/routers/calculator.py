from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from app.config import AHT_SECONDS, TARGET_SL, TARGET_TIME
from app.services.auth_service import require_user
from app.services.excel_parser import build_forecast_tables

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")

@router.get("/", response_class=HTMLResponse)
async def index(request: Request, user: dict = Depends(require_user)):
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    return templates.TemplateResponse(
        "calculator.html",
        {
            "request": request,
            "user": user,
            "tables": [],
            "error": "",
            "target_date": tomorrow,
            "aht": AHT_SECONDS,
            "target_sl": int(TARGET_SL * 100),
            "target_time": TARGET_TIME,
        },
    )

@router.post("/", response_class=HTMLResponse)
async def calculate(
    request: Request,
    file: UploadFile = File(...),
    target_date: str = Form(...),
    aht: int = Form(AHT_SECONDS),
    target_sl: int = Form(int(TARGET_SL * 100)),
    target_time: int = Form(TARGET_TIME),
    user: dict = Depends(require_user),
):
    tables = []
    error = ""
    try:
        content = await file.read()
        tables = build_forecast_tables(
            file_bytes=content,
            target_date_str=target_date,
            aht=aht,
            target_sl=target_sl / 100.0,
            target_time=target_time,
        )
    except Exception as e:
        error = f"Ошибка обработки файла: {str(e)}"

    return templates.TemplateResponse(
        "calculator.html",
        {
            "request": request,
            "user": user,
            "tables": tables,
            "error": error,
            "target_date": target_date,
            "aht": aht,
            "target_sl": target_sl,
            "target_time": target_time,
        },
    )