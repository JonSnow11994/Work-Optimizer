import hashlib, hmac, io, math, os, re, secrets, sqlite3
from datetime import datetime, timedelta
from typing import List, Optional
import openpyxl
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse

app = FastAPI()
AHT_SECONDS, TARGET_SL, TARGET_TIME, INTERVAL_SEC = 600, 0.80, 20, 3600
SECRET_KEY = os.environ.get("SECRET_KEY", "super-secret-key-change-me-12345")
DB_PATH = "users.db"

def hash_password(password: str, salt: Optional[str] = None) -> str:
    if not salt:
        salt = secrets.token_hex(16)
    pwd_hash = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()
    return f"{salt}${pwd_hash}"

def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, _ = stored_hash.split("$")
        return hmac.compare_digest(hash_password(password, salt), stored_hash)
    except ValueError:
        return False

def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, is_admin INTEGER NOT NULL DEFAULT 0)")
        if not conn.execute("SELECT id FROM users WHERE username = 'admin'").fetchone():
            conn.execute("INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)", ("admin", hash_password("admin123")))

init_db()

def sign_session(username: str) -> str:
    sig = hmac.new(SECRET_KEY.encode(), username.encode(), hashlib.sha256).hexdigest()
    return f"{username}|{sig}"

def get_current_user(request: Request) -> Optional[dict]:
    token = request.cookies.get("session")
    if not token or "|" not in token:
        return None
    username, sig = token.rsplit("|", 1)
    expected = hmac.new(SECRET_KEY.encode(), username.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute("SELECT username, is_admin FROM users WHERE username = ?", (username,)).fetchone()
        if row:
            return {"username": row[0], "is_admin": bool(row[1])}
    return None

def erlang_c(agents: int, intensity: float) -> float:
    if agents <= intensity:
        return 1.0
    s = sum((intensity ** k) / math.factorial(k) for k in range(agents))
    t = ((intensity ** agents) / math.factorial(agents)) * (agents / (agents - intensity))
    return t / (s + t)

def calculate_agents(calls: float) -> int:
    if not calls or calls <= 0:
        return 1
    intensity = (calls * AHT_SECONDS) / INTERVAL_SEC
    agents = max(1, math.ceil(intensity))
    while True:
        ec = erlang_c(agents, intensity)
        if 1.0 - ec * math.exp(-(agents - intensity) * (TARGET_TIME / AHT_SECONDS)) >= TARGET_SL:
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
        cells = "".join(f"<td>{int(v) if isinstance(v, float) and v.is_integer() else round(v, 1)}</td>" for v in values)
        body += f"<tr{tr_class}><td class='row-title'>{label}</td>{cells}</tr>"
    return f'<div class="table-block"><h3>{title}</h3><div class="table-wrap"><table><thead><tr><th>Показатель</th>{hours}</tr></thead><tbody>{body}</tbody></table></div></div>'

def render_navbar(user: dict) -> str:
    admin_link = '<a href="/admin" class="nav-btn">Админ-панель</a>' if user["is_admin"] else ""
    return f'<div class="navbar"><div>Вы вошли как: <b>{user["username"]}</b></div><div class="nav-links"><a href="/" class="nav-btn">Калькулятор</a>{admin_link}<a href="/logout" class="nav-btn logout">Выйти</a></div></div>'

BASE_CSS = """
body{font-family:Arial,sans-serif;margin:30px auto;padding:20px;background:#f4f6f9;color:#222}
.navbar{display:flex;justify-content:space-between;align-items:center;background:#fff;padding:12px 20px;border-radius:8px;box-shadow:0 2px 6px rgba(0,0,0,.06);margin-bottom:20px;font-size:14px}
.nav-links{display:flex;gap:10px}
.nav-btn{text-decoration:none;padding:6px 12px;background:#eef3f8;color:#0056b3;border-radius:5px;font-weight:bold}
.nav-btn.logout{background:#fdecea;color:#b71c1c}
.card{background:#fff;padding:25px;border-radius:10px;box-shadow:0 4px 12px rgba(0,0,0,.08);margin-bottom:20px}
"""

@app.get("/login", response_class=HTMLResponse)
async def login_page(error: str = ""):
    err_html = f'<div style="background:#fdecea;color:#b71c1c;padding:10px;border-radius:6px;margin-bottom:15px;font-size:13px;text-align:center">{error}</div>' if error else ""
    return f"""<!DOCTYPE html><html lang="ru"><head><meta charset="UTF-8"><title>Вход</title><style>{BASE_CSS} body{{max-width:400px;margin-top:80px}} .fg{{margin-bottom:16px}} label{{display:block;font-weight:bold;margin-bottom:6px;font-size:14px}} input{{padding:10px;width:100%;box-sizing:border-box;border:1px solid #ccc;border-radius:6px}} button{{padding:12px;width:100%;background:#0056b3;color:#fff;border:none;border-radius:6px;cursor:pointer;font-size:16px;font-weight:bold}}</style></head>
    <body><div class="card"><h2 style="margin-top:0;text-align:center">Авторизация</h2>{err_html}
    <form action="/login" method="post">
        <div class="fg"><label>Логин:</label><input type="text" name="username" required autofocus></div>
        <div class="fg"><label>Пароль:</label><input type="password" name="password" required></div>
        <button type="submit">Войти</button>
    </form></div></body></html>"""

@app.post("/login")
async def login_action(username: str = Form(...), password: str = Form(...)):
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE username = ?", (username.strip(),)).fetchone()
    if not row or not verify_password(password, row[0]):
        return RedirectResponse(url="/login?error=Неверный+логин+или+пароль", status_code=303)
    response = RedirectResponse(url="/", status_code=303)
    response.set_cookie(key="session", value=sign_session(username.strip()), httponly=True, samesite="lax")
    return response

@app.get("/logout")
async def logout():
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie("session")
    return response

@app.get("/admin", response_class=HTMLResponse)
async def admin_panel(request: Request, msg: str = "", err: str = ""):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    if not user["is_admin"]:
        raise HTTPException(403, "Доступ запрещен.")
    with sqlite3.connect(DB_PATH) as conn:
        users = conn.execute("SELECT id, username, is_admin FROM users ORDER BY id").fetchall()
    rows_html = ""
    for uid, uname, is_adm in users:
        role = "Администратор" if is_adm else "Пользователь"
        del_btn = f'<form action="/admin/delete" method="post" style="margin:0"><input type="hidden" name="user_id" value="{uid}"><button type="submit" style="background:#d93025;color:#fff;border:none;padding:5px 10px;border-radius:4px;cursor:pointer;font-size:12px">Удалить</button></form>' if uname != user["username"] else '<span style="color:#888;font-size:12px">Текущий</span>'
        rows_html += f"<tr><td>{uid}</td><td><b>{uname}</b></td><td>{role}</td><td>{del_btn}</td></tr>"
    alert = f'<div style="background:#e6f4ea;color:#137333;padding:10px;border-radius:6px;margin-bottom:15px">{msg}</div>' if msg else (f'<div style="background:#fdecea;color:#b71c1c;padding:10px;border-radius:6px;margin-bottom:15px">{err}</div>' if err else "")
    return f"""<!DOCTYPE html><html lang="ru"><head><meta charset="UTF-8"><title>Админ-панель</title><style>{BASE_CSS} body{{max-width:750px}} .form-inline{{display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end}} .fg{{flex:1;min-width:150px}} label{{display:block;font-weight:bold;margin-bottom:5px;font-size:13px}} input[type="text"]{{padding:9px;width:100%;box-sizing:border-box;border:1px solid #ccc;border-radius:6px}} table{{width:100%;border-collapse:collapse;margin-top:10px;font-size:14px}} th,td{{border-bottom:1px solid #eee;padding:10px;text-align:left}}</style></head>
    <body>{render_navbar(user)}<div class="card"><h3 style="margin-top:0">Выдать доступ новому пользователю</h3>{alert}
    <form action="/admin/create" method="post" class="form-inline">
        <div class="fg"><label>Логин:</label><input type="text" name="username" required></div>
        <div class="fg"><label>Пароль:</label><input type="text" name="password" required></div>
        <div style="display:flex;align-items:center;gap:6px;padding-bottom:10px;font-size:13px"><input type="checkbox" name="is_admin" id="adm"><label for="adm" style="margin:0">Админ</label></div>
        <button type="submit" style="padding:10px 18px;background:#137333;color:#fff;border:none;border-radius:6px;cursor:pointer;font-weight:bold">Создать</button>
    </form></div><div class="card"><h3 style="margin-top:0">Список пользователей</h3><table><thead><tr><th>ID</th><th>Логин</th><th>Роль</th><th>Действие</th></tr></thead><tbody>{rows_html}</tbody></table></div></body></html>"""

@app.post("/admin/create")
async def create_user(request: Request, username: str = Form(...), password: str = Form(...), is_admin: Optional[str] = Form(None)):
    user = get_current_user(request)
    if not user or not user["is_admin"]:
        raise HTTPException(403, "Доступ запрещен.")
    uname = username.strip()
    if not uname or not password:
        return RedirectResponse(url="/admin?err=Заполните+логин+и+пароль", status_code=303)
    try: