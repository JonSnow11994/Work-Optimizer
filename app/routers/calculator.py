from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from app.database import get_calc_settings
from app.services.auth_service import require_user
from app.services.excel_parser import build_forecast_tables

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")

@router.get("/", response_class=HTMLResponse)
async def index(request: Request, user: dict = Depends(require_user)):
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    return templates.TemplateResponse(
        request,
        "calculator.html",
        {
            "user": user,
            "tables": [],
            "error": "",
            "target_date": tomorrow,
        },
    )

@router.post("/", response_class=HTMLResponse)
async def calculate(
    request: Request,
    file: UploadFile = File(...),
    target_date: str = Form(...),
    user: dict = Depends(require_user),
):
    tables = []
    error = ""
    cfg = get_calc_settings()
    try:
        content = await file.read()
        tables = build_forecast_tables(
            file_bytes=content,
            target_date_str=target_date,
            aht=cfg["aht"],
            target_sl=cfg["target_sl"] / 100.0,
            target_time=cfg["target_time"],
        )
    except Exception as e:
        error = f"Ошибка обработки файла: {str(e)}"

    return templates.TemplateResponse(
        request,
        "calculator.html",
        {
            "user": user,
            "tables": tables,
            "error": error,
            "target_date": target_date,
        },
    )
