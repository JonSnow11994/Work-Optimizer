import hashlib
import hmac
import secrets
import sqlite3
from typing import Optional
from fastapi import HTTPException, Request
from app.config import DB_PATH, SECRET_KEY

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
        row = conn.execute(
            "SELECT username, is_admin FROM users WHERE username = ?", (username,)
        ).fetchone()
        if row:
            return {"username": row[0], "is_admin": bool(row[1])}
    return None

def require_user(request: Request) -> dict:
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=303, headers={"Location": "/login"})
    return user

def require_admin(request: Request) -> dict:
    user = require_user(request)
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="Доступ запрещен.")
    return user