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
    DZEN_URL,
    PDF_GUIDES_DIR,
    REPO_ROOT,
    SYNC_ISSUE_PATH,
    TELEGRAM_ADMIN_CHAT_ID_DEFAULT,
    TELEGRAM_CAPTION_MAX_LEN,
    TELEGRAM_CHANNEL,
    TELEGRAM_CONTACT,
    TELEGRAM_LEAD_BOT_URL,
    TELEGRAM_LEAD_BOT_USERNAME,
    TELEGRAM_TEXT_MAX_LEN,
    TELEGRAM_URL,
    VK_URL,
)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_ADMIN_CHAT_ID = (os.getenv("TELEGRAM_ADMIN_CHAT_ID") or TELEGRAM_ADMIN_CHAT_ID_DEFAULT).strip()

_env_channel_id = (os.getenv("TELEGRAM_CHANNEL_ID") or "").strip()
_env_chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
if _env_channel_id:
    TELEGRAM_CHAT_ID = _env_channel_id
elif (
    _env_chat_id
    and _env_chat_id != TELEGRAM_ADMIN_CHAT_ID
    and (_env_chat_id.startswith("@") or _env_chat_id.startswith("-100"))
):
    TELEGRAM_CHAT_ID = _env_chat_id
else:
    TELEGRAM_CHAT_ID = TELEGRAM_CHANNEL

BOT_USERNAME = (
    os.getenv("TELEGRAM_LEAD_BOT_USERNAME") or TELEGRAM_LEAD_BOT_USERNAME or "OtchetDzenBot"
).strip().lstrip("@") or "OtchetDzenBot"
LEAD_BOT_URL = TELEGRAM_URL
HF_TOKEN = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_TOKEN")
CF_ACCOUNT_ID = os.getenv("CF_ACCOUNT_ID") or os.getenv("CLOUDFLARE_ACCOUNT_ID")
CF_API_TOKEN = os.getenv("CF_API_TOKEN") or os.getenv("CLOUDFLARE_API_TOKEN")

# Лаконичная кросс-навигация экосистемы «НейроСети 2027» (без ссылок на ботов)
MONETIZATION_CTA = (
    f'📖 <a href="{DZEN_URL}">Разборы в Дзене</a> · '
    f'<a href="{VK_URL}">ВК</a> · '
    f'<a href="{TELEGRAM_URL}">{BRAND_NAME}</a>'
)


def build_synced_cta(dzen_article_url: str = "") -> str:
    """Формирует точную ссылку на конкретную статью Дзена (если известна) + перелинковку на ВК и канал."""
    clean_dzen = (dzen_article_url or "").strip()
    if clean_dzen and clean_dzen != DZEN_URL:
        return (
            f'📖 <a href="{clean_dzen}">Полный разбор этой темы в Дзене</a> · '
            f'<a href="{VK_URL}">ВК</a> · '
            f'<a href="{TELEGRAM_URL}">{BRAND_NAME}</a>'
        )
    return MONETIZATION_CTA


IMAGE_DIR = BASE_DIR / "temp_images"
VIDEO_DIR = BASE_DIR / "temp_videos"
ARCHIVE_DIR = BASE_DIR / "archive"
HISTORY_FILE = BASE_DIR / "posted_history.json"
GOODIES_HISTORY_FILE = BASE_DIR / "goodies_history.json"
GOODIES_DIR = REPO_ROOT / "Программирование" / "neuro_prompts_catalog" / "packs"
PDF_OUTPUT_DIR = PDF_GUIDES_DIR
TOPIC_MEMORY_FILE = DEFAULT_TOPIC_MEMORY_PATH
LATEST_ISSUE_FILE = SYNC_ISSUE_PATH
CAPTION_MAX_LEN = TELEGRAM_CAPTION_MAX_LEN
TEXT_MAX_LEN = TELEGRAM_TEXT_MAX_LEN

IMAGE_DIR.mkdir(exist_ok=True)
VIDEO_DIR.mkdir(exist_ok=True)
ARCHIVE_DIR.mkdir(exist_ok=True)

RSS_FEEDS = [feed["url"] for feed in CURATED_AI_RSS_FEEDS]

SYSTEM_INSTRUCTION = f"""Ты — автор личного блога-практика «{BRAND_NAME}» ({TELEGRAM_CHANNEL}, текущий год: {CURRENT_YEAR}).
Пиши ОТ ПЕРВОГО ЛИЦА без имени автора для широкой аудитории (специалисты, менеджеры, бизнес) — простым, живым языком с честными плюсами и минусами.
Чередуй короткие заметки с картинкой (sendPhoto <= 950 симв.) и развёрнутые текстовые разборы/шпаргалки (с <code> и <blockquote expandable>).
Никакого дешёвого байта на комментарии в конце, никаких ссылок на ботов и никаких сырых .md-файлов.
"""
