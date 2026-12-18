import sqlite3
from typing import Optional
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from app.database import get_calc_settings, get_db, update_calc_settings
from app.services.auth_service import hash_password, require_admin

router = APIRouter(prefix="/admin")
templates = Jinja2Templates(directory="app/templates")

@router.get("", response_class=HTMLResponse)
async def admin_panel(
    request: Request, msg: str = "", err: str = "", user: dict = Depends(require_admin)
):
    with get_db() as conn:
        users = conn.execute("SELECT id, username, is_admin FROM users ORDER BY id").fetchall()
    calc_settings = get_calc_settings()
    return templates.TemplateResponse(
        request,
        "admin.html",
        {
            "user": user,
            "users": users,
            "settings": calc_settings,
            "msg": msg,
            "err": err,
        },
    )

@router.post("/settings")
async def save_settings(
    aht: int = Form(...),
    target_sl: int = Form(...),
    target_time: int = Form(...),
    user: dict = Depends(require_admin),
):
    if aht < 1 or not (1 <= target_sl <= 99) or target_time < 1:
        return RedirectResponse(url="/admin?err=Некорректные+параметры+расчета", status_code=303)
    update_calc_settings(aht=aht, target_sl=target_sl, target_time=target_time)
    return RedirectResponse(url="/admin?msg=Параметры+расчета+сохранены", status_code=303)

@router.post("/create")
async def create_user(
    username: str = Form(...),
    password: str = Form(...),
    is_admin: Optional[str] = Form(None),
    user: dict = Depends(require_admin),
):
    uname = username.strip()
    if not uname or not password:
        return RedirectResponse(url="/admin?err=Заполните+логин+и+пароль", status_code=303)
    try:
        with get_db() as conn:
            conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
                (uname, hash_password(password), 1 if is_admin else 0),
            )
        return RedirectResponse(url="/admin?msg=Пользователь+создан", status_code=303)
    except sqlite3.IntegrityError:
        return RedirectResponse(url="/admin?err=Логин+уже+занят", status_code=303)

@router.post("/delete")
async def delete_user(user_id: int = Form(...), user: dict = Depends(require_admin)):
    with get_db() as conn:
        conn.execute("DELETE FROM users WHERE id = ? AND username != ?", (user_id, user["username"]))
    return RedirectResponse(url="/admin?msg=Пользователь+удален", status_code=303)
