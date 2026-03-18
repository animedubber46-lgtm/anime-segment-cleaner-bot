import os
from dotenv import load_dotenv

load_dotenv()


def _require(key: str) -> str:
    val = os.getenv(key)
    if not val:
        raise RuntimeError(f"Missing required environment variable: {key}")
    return val


API_ID: int = int(_require("API_ID"))
API_HASH: str = _require("API_HASH")
BOT_TOKEN: str = _require("BOT_TOKEN")
OWNER_ID: int = int(_require("OWNER_ID"))

MONGO_URI: str = _require("MONGO_URI")
DB_NAME: str = os.getenv("DB_NAME", "anime_cleaner_bot")

TEMP_DIR: str = os.getenv("TEMP_DIR", "./temp")
MAX_CONCURRENT_TASKS: int = int(os.getenv("MAX_CONCURRENT_TASKS", "10"))

LOGS_DIR: str = "./logs"

os.makedirs(TEMP_DIR, exist_ok=True)
os.makedirs(LOGS_DIR, exist_ok=True)
