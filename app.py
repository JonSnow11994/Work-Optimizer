import hashlib
import hmac
import io
import math
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta
from typing import List, Optional

import openpyxl
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse

app = FastAPI()

# Настройки расчета
AHT_SECONDS, TARGET_SL, TARGET_TIME, INTERVAL_SEC = 600, 0.80, 20, 3600

# Настройки безопасности и БД
SECRET_KEY = os.environ.get("SECRET_KEY", "super-secret-key-change-me-12345")
DB_PATH = "users.db"


# --- РАБОТА С БАЗОЙ ДАННЫХ И АВТОРИЗАЦИЕЙ ---
def hash_password(password: str, salt: Optional[str] = None) -> str:
    if not salt:
        salt = secrets.token_hex(16)
    pwd_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000
    ).hex()
    return f"{salt}${pwd_hash}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, _ = stored_hash.split("$")
        return hmac.compare_digest(hash_password(password, salt), stored_hash)
    except ValueError:
        return False


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                is_admin INTEGER NOT NULL DEFAULT 0
            )
        """)
        cur = conn.execute("SELECT id FROM users WHERE username = 'admin'")
        if not cur.fetchone():
            conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
                ("admin", hash_password("admin123")),
            )


init_db()


def sign_session(username: str) -> str:
    sig = hmac.new(
        SECRET_KEY.encode(), username.encode(), hashlib.sha256
    ).hexdigest()
    return f"{username}|{sig}"


def get_current_user(request: Request) -> Optional[dict]:
    token = request.cookies.get("session")
    if not token or "|" not in token:
        return None
    username, sig = token.rsplit("|", 1)
    expected_sig = hmac.new(
        SECRET_KEY.encode(), username.encode(), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        return None

    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.execute(
            "SELECT username, is_admin FROM users WHERE username = ?",
            (username,),
        )
        row = cur.fetchone()
        if row:
            return {"username": row[0], "is_admin": bool(row[1])}
    return None


# --- ЛОГИКА РАСЧЕТА ЭРЛАНГА ---
def erlang_c(agents: int, intensity: float) -> float:
    if agents <= intensity:
        return 1.0
    s = sum((intensity**k) / math.factorial(k) for k in range(agents))
    t = ((intensity**agents) / math.factorial(agents)) * (
        agents / (agents - intensity)
    )
    return t / (s + t)


def calculate_agents(calls: float) -> int:
    if not calls or calls <= 0:
        return 1
    intensity = (calls * AHT_SECONDS) / INTERVAL_SEC
    agents = max(1, math.ceil(intensity))
    while True:
        ec = erlang_c(agents, intensity)
        if (
            1.0 - ec * math.exp(-(agents - intensity) * (TARGET_TIME / AHT_SECONDS))
            >= TARGET_SL
        ):
            return agents
        agents += 1


def get_source_date(dt: datetime) -> datetime:
    wd = dt.weekday()
    if wd == 0:
        return dt - timedelta(days=3)
    if wd in (5, 6):
        return dt - timedelta(days=7)
    return dt - timedelta(days=1)


def render_table(title: str, rows: list) -> str:
    hours = "".join(f"<th>{h:02d}:00</th>" for h in range(24))
    body = ""
    for label, values, is_plan in rows:
        tr_class = ' class="plan-row"' if is_plan else ""
        cells = "".join(
            f"<td>{int(v) if isinstance(v, float) and v.is_integer() else round(v, 1)}</td>"
            for v in values
        )
        body += f"<tr{tr_class}><td class='row-title'>{label}</td>{cells}</tr>"
    return f"""
    <div class="table-block">
        <h3>{title}</h3>
        <div class="table-wrap">
            <table>
                <thead><tr><th>Показатель</th>{hours}</tr></thead>
                <tbody>{body}</tbody>
            </table>
        </div>
    </div>
    """


def render_navbar(user: dict) -> str:
    admin_link = (
        '<a href="/admin" class="nav-btn">Админ-панель</a>'
        if user["is_admin"]
        else ""
    )
    return f"""
    <div class="navbar">
        <div>Вы вошли как: <b>{user['username']}</b></div>
        <div class="nav-links">
            <a href="/" class="nav-btn">Калькулятор</a>
            {admin_link}
            <a href="/logout" class="nav-btn logout">Выйти</a>
        </div>
    </div>
    """


# --- МАРШРУТЫ АВТОРИЗАЦИИ ---
@app.get("/login", response_class=HTMLResponse)
async def login_page(error: str = ""):
    err_html = f'<div class="error">{error}</div>' if error else ""
    return f"""<!DOCTYPE html><html lang="ru"><head><meta charset="UTF-8"><title>Вход в систему</title>
    <style>
        body{{font-family:Arial,sans-serif;max-width:400px;margin:80px auto;padding:20px;background:#f4f6f9}}
        .card{{background:#fff;padding:30px;border-radius:10px;box-shadow:0 4px 12px rgba(0,0,0,.08)}}
        h2{{margin-top:0;text-align:center;color:#222}}
        .fg{{margin-bottom:16px}} label{{display:block;font-weight:bold;margin-bottom:6px;font-size:14px}}
        input{{padding:10px;width:100%;box-sizing:border-box;border:1px solid #ccc;border-radius:6px;font-size:14px}}
        button{{padding:12px;width:100%;background:#0056b3;color:#fff;border:none;border-radius:6px;cursor:pointer;font-size:16px;font-weight:bold}}
        button:hover{{background:#004494}}
        .error{{background:#fdecea;color:#b71c1c;padding:10px;border-radius:6px;margin-bottom:15px;font-size:13px;text-align:center}}
    </style></head><body><div class="card"><h2>Авторизация</h2>
    {err_html}
    <form action="/login" method="post">
        <div class="fg"><label>Логин:</label><input type="text" name="username" required autofocus></div>
        <div class="fg"><label>Пароль:</label><input type="password" name="password" required></div>
        <button type="submit">Войти</button>
    </form></div></body></html>"""


@app.post("/login")
async def login_action(username: str = Form(...), password: str = Form(...)):
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.execute(
            "SELECT password_hash FROM users WHERE username = ?",
            (username.strip(),),
        )
        row = cur.fetchone()

    if not row or not verify_password(password, row[0]):
        return RedirectResponse(
            url="/login?error=Неверный+логин+или+пароль", status_code=303
        )

    response = RedirectResponse(url="/", status_code=303)
    response.set_cookie(
        key="session",
        value=sign_session(username.strip()),
        httponly=True,
        samesite="lax",
    )
    return response


@app.get("/logout")
async def logout():
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie("session")
    return response


# --- ПАНЕЛЬ АДМИНИСТРАТОРА ---
@app.get("/admin", response_class=HTMLResponse)
async def admin_panel(request: Request, msg: str = "", err: str = ""):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    if not user["is_admin"]:
        raise HTTPException(403, "Доступ запрещен. Требуются права администратора.")

    with sqlite3.connect(DB_PATH) as conn:
        users = conn.execute(
            "SELECT id, username, is_admin FROM users ORDER BY id"
        ).fetchall()

    rows_html = ""
    for uid, uname, is_adm in users:
        role = "Администратор" if is_adm else "Пользователь"
        del_btn = (
            f"""<form action="/admin/delete" method="post" style="margin:0;">
                    <input type="hidden" name="user_id" value="{uid}">
                    <button type="submit" class="btn-del">Удалить</button>
                </form>"""
            if uname != user["username"]
            else "<span style='color:#888;font-size:12px;'>Текущий</span>"
        )
        rows_html += f"<tr><td>{uid}</td><td><b>{uname}</b></td><td>{role}</td><td>{del_btn}</td></tr>"

    alert = ""
    if msg:
        alert = f'<div class="alert ok">{msg}</div>'
    elif err:
        alert = f'<div class="alert err">{err}</div>'

    return f"""<!DOCTYPE html><html lang="ru"><head><meta charset="UTF-8"><title>Панель администратора</title>
    <style>
        body{{font-family:Arial,sans-serif;max-width:750px;margin:30px auto;padding:20px;background:#f4f6f9}}
        .navbar{{display:flex;justify-content:space-between;align-items:center;background:#fff;padding:12px 20px;border-radius:8px;box-shadow:0 2px 6px rgba(0,0,0,.06);margin-bottom:20px;font-size:14px}}
        .nav-links{{display:flex;gap:10px}}
        .nav-btn{{text-decoration:none;padding:6px 12px;background:#eef3f8;color:#0056b3;border-radius:5px;font-weight:bold}}
        .nav-btn.logout{{background:#fdecea;color:#b71c1c}}
        .card{{background:#fff;padding:25px;border-radius:10px;box-shadow:0 4px 12px rgba(0,0,0,.08);margin-bottom:20px}}
        h2,h3{{margin-top:0}}
        .form-inline{{display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end}}
        .fg{{flex:1;min-width:150px}} label{{display:block;font-weight:bold;margin-bottom:5px;font-size:13px}}
        input[type="text"],input[type="password"]{{padding:9px;width:100%;box-sizing:border-box;border:1px solid #ccc;border-radius:6px}}
        .chk{{display:flex;align-items:center;gap:6px;padding-bottom:10px;font-size:13px}}
        button.btn-add{{padding:10px 18px;background:#137333;color:#fff;border:none;border-radius:6px;cursor:pointer;font-weight:bold}}