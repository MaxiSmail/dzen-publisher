import os
import sys
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
PROGRAMMING_DIR = Path(__file__).resolve().parents[2]
if str(PROGRAMMING_DIR) not in sys.path:
    sys.path.insert(0, str(PROGRAMMING_DIR))

load_dotenv(BASE_DIR / ".env")
load_dotenv()

from neuro_core.config_shared import (  # noqa: E402
    BRAND_NAME,
    CURATED_AI_RSS_FEEDS,
    CURRENT_YEAR,
    DEFAULT_TOPIC_MEMORY_PATH,
    DZEN_RSS_URL,
    DZEN_URL,
    REPO_ROOT,
    SYNC_ISSUE_PATH,
    TELEGRAM_ADMIN_CHAT_ID_DEFAULT,
    TELEGRAM_CHANNEL,
    TELEGRAM_LEAD_BOT_USERNAME,
    TELEGRAM_URL,
    VK_GROUP_ID_DEFAULT,
    VK_HANDLE,
)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
VK_ACCESS_TOKEN = os.getenv("VK_ACCESS_TOKEN")
VK_USER_TOKEN = os.getenv("VK_USER_TOKEN")
VK_GROUP_ID = os.getenv("VK_GROUP_ID") or VK_GROUP_ID_DEFAULT
HF_TOKEN = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_TOKEN")
CF_ACCOUNT_ID = os.getenv("CF_ACCOUNT_ID") or os.getenv("CLOUDFLARE_ACCOUNT_ID")
CF_API_TOKEN = os.getenv("CF_API_TOKEN") or os.getenv("CLOUDFLARE_API_TOKEN")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
TELEGRAM_ADMIN_CHAT_ID = os.getenv("TELEGRAM_ADMIN_CHAT_ID") or TELEGRAM_ADMIN_CHAT_ID_DEFAULT
BOT_USERNAME = (
    os.getenv("TELEGRAM_LEAD_BOT_USERNAME") or TELEGRAM_LEAD_BOT_USERNAME or "OtchetDzenBot"
).strip().lstrip("@") or "OtchetDzenBot"
TELEGRAM_LEAD_BOT_URL = f"https://t.me/{BOT_USERNAME}?start=prompts2026"

DZEN_CHANNEL_RSS = DZEN_RSS_URL
DZEN_ARCHIVE_DIR = REPO_ROOT / ".agents" / "skills" / "dzen_publisher" / "scripts" / "archive"
TOPIC_MEMORY_FILE = DEFAULT_TOPIC_MEMORY_PATH
LATEST_ISSUE_FILE = SYNC_ISSUE_PATH

RSS_FEEDS = [feed["url"] for feed in CURATED_AI_RSS_FEEDS]

IMAGE_DIR = BASE_DIR / "temp_images"
VIDEO_DIR = BASE_DIR / "temp_videos"
HISTORY_FILE = BASE_DIR / "posted_history.json"

IMAGE_DIR.mkdir(exist_ok=True)
VIDEO_DIR.mkdir(exist_ok=True)

SYSTEM_INSTRUCTION_VK = f"""Ты — автор личного блога-практика сообщества ВКонтакте «{BRAND_NAME}» ({VK_HANDLE}, текущий год: {CURRENT_YEAR}).
Пиши ОТ ПЕРВОГО ЛИЦА без имени автора для широкой аудитории (специалисты, менеджеры, бизнес) — простым живым языком, с честными плюсами и минусами.
ТОЛЬКО чистый текст (без HTML, без `>>>`, без КАПСА), 1050–1750 символов.
В конце — чёткий вывод без дешёвых вопросов читателям и прямые ссылки на полную статью в Дзене ({DZEN_URL}) и Telegram {TELEGRAM_CHANNEL} ({TELEGRAM_URL}).
"""
