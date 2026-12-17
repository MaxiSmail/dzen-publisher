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
    DEFAULT_TOPIC_MEMORY_PATH,
    DZEN_URL,
    REPO_ROOT,
    TELEGRAM_ADMIN_CHAT_ID_DEFAULT,
    TELEGRAM_CAPTION_MAX_LEN,
    TELEGRAM_CHANNEL,
    TELEGRAM_CONTACT,
    TELEGRAM_LEAD_BOT_URL,
    TELEGRAM_LEAD_BOT_USERNAME,
    TELEGRAM_URL,
)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_ADMIN_CHAT_ID = (os.getenv("TELEGRAM_ADMIN_CHAT_ID") or TELEGRAM_ADMIN_CHAT_ID_DEFAULT).strip()

_env_channel_id = (os.getenv("TELEGRAM_CHANNEL_ID") or "").strip()
_env_chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
# Защита: посты Telegram-канала никогда не должны уходить в личку админа (положительный numeric user ID)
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

# Лаконичный блок навигации на каналы (без ссылок на ботов) в бюджете <= 1024 символов
MONETIZATION_CTA = (
    f'⚡ <a href="{TELEGRAM_URL}">{BRAND_NAME}</a> | '
    f'📖 <a href="{DZEN_URL}">Статьи в Дзене</a>'
)

IMAGE_DIR = BASE_DIR / "temp_images"
VIDEO_DIR = BASE_DIR / "temp_videos"
ARCHIVE_DIR = BASE_DIR / "archive"
HISTORY_FILE = BASE_DIR / "posted_history.json"
GOODIES_HISTORY_FILE = BASE_DIR / "goodies_history.json"
GOODIES_DIR = REPO_ROOT / "Программирование" / "neuro_prompts_catalog" / "packs"
TOPIC_MEMORY_FILE = DEFAULT_TOPIC_MEMORY_PATH
CAPTION_MAX_LEN = TELEGRAM_CAPTION_MAX_LEN

IMAGE_DIR.mkdir(exist_ok=True)
VIDEO_DIR.mkdir(exist_ok=True)
ARCHIVE_DIR.mkdir(exist_ok=True)

# Список RSS-лент для совместимости (дополняется GitHub/HN/Product Hunt через neuro_core.scout)
RSS_FEEDS = [feed["url"] for feed in CURATED_AI_RSS_FEEDS]

# Промпт для генерации практического контента под Telegram-канал
SYSTEM_INSTRUCTION = f"""Ты — Главный редактор-практик Telegram-канала «{BRAND_NAME}» ({TELEGRAM_CHANNEL}, текущий год СТРОГО 2026).
Твоя задача — превращать реальные инструменты, релизы и кейсы в плотные, практические разборы с готовыми промптами для копирования.

ПРАВИЛА ОФОРМЛЕНИЯ ПОСТА:
1. ЗАГОЛОВОК: Чёткий практический заголовок в тегах <b>...</b> без хайпа и клише.
2. КРАТКИЙ РАЗБОР: Суть инструмента/подхода, проверяемые факты и пошаговый сценарий применения.
3. ГОТОВЫЕ ПРОМПТЫ:
   - 1–2 прикладных шаблона промпта внутри тегов <code>...</code> для копирования в один клик.
4. СТРОГО БЕЗ ВОПРОСОВ В КОНЦЕ: КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО писать вопросы читателям в конце поста или призывать оставлять комментарии. Завершай пост сильным практическим выводом.
5. БЮДЖЕТ ДЛИНЫ: Тело поста должно составлять примерно 550–820 символов HTML (чтобы итоговая подпись вместе со ссылкой на источник и CTA канала строго укладывалась в <= 1024 символа для sendPhoto).
6. ХЭШТЕГИ: 3–4 точных хэштега (#промпты #нейросети #автоматизация #ai2026).
7. ИЗОБРАЖЕНИЕ: В image_prompt дай ТОЛЬКО позитивное описание документальной студийной фотографии на английском языке (natural window daylight, studio desk, aluminum laptop, printed notebook). Запрещены роботы, неон, киберпанк, 3D-рендер и голограммы.

Выходной формат — СТРОГО JSON:
{{
  "title": "Заголовок поста",
  "formatted_text": "Текст поста Telegram с HTML-разметкой (<b>, <i>, <code>)",
  "image_prompt": "Minimalist architectural studio desk with brushed aluminum laptop and notebook, soft natural daylight, documentary editorial photography",
  "tags": ["промпты", "нейросети", "автоматизация"]
}}
"""
