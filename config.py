
import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    TOKEN = os.getenv("DISCORD_TOKEN")
    PREFIX = os.getenv("PREFIX", "?")

    DATABASE_PATH = os.getenv(
        "DATABASE_PATH",
        "database/penitent.db"
    )

    OWNER_ID = int(os.getenv("OWNER_ID", "0"))

    DASHBOARD_URL = os.getenv(
        "DASHBOARD_URL",
        "http://localhost:5000"
    )

    VERSION = "1.0.0"
    BOT_NAME = "Penitent"
