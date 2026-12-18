from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from app.database import get_db
from app.services.auth_service import sign_session, verify_password

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")

@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, error: str = ""):
    return templates.TemplateResponse("login.html", {"request": request, "error": error, "user": None})

@router.post("/login")
async def login_action(username: str = Form(...), password: str = Form(...)):
    with get_db() as conn:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE username = ?", (username.strip(),)
        ).fetchone()
    if not row or not verify_password(password, row[0]):
        return RedirectResponse(url="/login?error=Неверный+логин+или+пароль", status_code=303)
    response = RedirectResponse(url="/", status_code=303)
    response.set_cookie(
        key="session", value=sign_session(username.strip()), httponly=True, samesite="lax"
    )
    return response

@router.get("/logout")
async def logout():
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie("session")
    return response