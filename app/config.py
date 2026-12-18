import os
from dotenv import load_dotenv

load_dotenv()

SECRET_KEY = os.getenv("SECRET_KEY", "fallback-secret-key-change-me")
DB_PATH = os.getenv("DB_PATH", "users.db")
DEFAULT_ADMIN_PASS = os.getenv("DEFAULT_ADMIN_PASS", "admin123")

AHT_SECONDS = 600
TARGET_SL = 0.80
TARGET_TIME = 20
INTERVAL_SEC = 3600