import sqlite3
from app.config import (
    AHT_SECONDS,
    DB_PATH,
    DEFAULT_ADMIN_PASS,
    TARGET_SL,
    TARGET_TIME,
)
from app.services.auth_service import hash_password

def get_db():
    return sqlite3.connect(DB_PATH)

def init_db():
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                is_admin INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        if not conn.execute("SELECT id FROM users WHERE username = 'admin'").fetchone():
            conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
                ("admin", hash_password(DEFAULT_ADMIN_PASS)),
            )

        defaults = {
            "aht": str(AHT_SECONDS),
            "target_sl": str(int(TARGET_SL * 100)),
            "target_time": str(TARGET_TIME),
        }
        for k, v in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v)
            )

def get_calc_settings() -> dict:
    with get_db() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    data = {k: v for k, v in rows}
    return {
        "aht": int(data.get("aht", AHT_SECONDS)),
        "target_sl": int(data.get("target_sl", int(TARGET_SL * 100))),
        "target_time": int(data.get("target_time", TARGET_TIME)),
    }

def update_calc_settings(aht: int, target_sl: int, target_time: int):
    with get_db() as conn:
        conn.execute("UPDATE settings SET value = ? WHERE key = 'aht'", (str(aht),))
        conn.execute("UPDATE settings SET value = ? WHERE key = 'target_sl'", (str(target_sl),))
        conn.execute("UPDATE settings SET value = ? WHERE key = 'target_time'", (str(target_time),))
