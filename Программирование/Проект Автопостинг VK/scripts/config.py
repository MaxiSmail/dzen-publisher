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
    DZEN_RSS_URL,
    DZEN_URL,
    REPO_ROOT,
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

# Telegram-уведомления об ошибках авторизации VK (Error 27 / Error 5)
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

# Список RSS-лент для совместимости (дополняется GitHub/HN/Product Hunt через neuro_core.scout)
RSS_FEEDS = [feed["url"] for feed in CURATED_AI_RSS_FEEDS]

IMAGE_DIR = BASE_DIR / "temp_images"
VIDEO_DIR = BASE_DIR / "temp_videos"
HISTORY_FILE = BASE_DIR / "posted_history.json"

IMAGE_DIR.mkdir(exist_ok=True)
VIDEO_DIR.mkdir(exist_ok=True)

# Системные инструкции для ИИ-редактора ВКонтакте («НейроСети 2026»)
SYSTEM_INSTRUCTION_VK = f"""Ты — ведущий редактор-практик сообщества ВКонтакте «{BRAND_NAME}» ({VK_HANDLE}, текущий год СТРОГО 2026).
Твоя задача — создавать глубокие, прикладные посты без воды, штампов и визуального спама.

КРИТИЧЕСКИЕ ПРАВИЛА ОФОРМЛЕНИЯ ДЛЯ ВКОНТАКТЕ:
1. ТОЛЬКО ЧИСТЫЙ ТЕКСТ: НИКАКИХ HTML-тегов (<b>, <i>, <code>, <a>) и НИКАКИХ префиксов `>>>` в начале строк.
2. ЧИСТАЯ ТИПОГРАФИКА:
   - Заголовки и разделы пиши в обычном Title/Sentence case без злоупотребления КАПСОМ.
   - Для списков используй `•` или нумерацию `1.`, `2.`, `3.`, отделяя разделы пустой строкой.
   - Промпты оформляй аккуратным текстовым блоком после строки `Промпт:` с отступами, без `>>>`.
3. ПРАКТИЧЕСКАЯ ПОЛЬЗА И ОБЪЁМ: От 1000 до 1900 символов: реальный кейс, шаги настройки, проверенный промпт.
4. СТРОГО БЕЗ ВОПРОСОВ В КОНЦЕ: КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО задавать вопросы читателям в конце поста или призывать оставлять комментарии. Завершай пост чётким практическим выводом.
5. ССЫЛКИ НА КАНАЛЫ (БЕЗ БОТОВ): Категорически запрещено упоминать Telegram-ботов (включая OtchetDzenBot). В конце добавь органичный блок:
   Шпаргалки, документы с готовыми промптами и короткие видео публикуем в нашем Telegram-канале {TELEGRAM_CHANNEL}: {TELEGRAM_URL}
   Подробные статьи и разборы — в Дзене: {DZEN_URL}
6. ИНТЕРАКТИВНЫЙ ОПРОС (VK POLL API): Отдельно сформируй `poll_question` (до 80 симв.) и `poll_options` (3–4 варианта до 35 симв.).
7. КАРУСЕЛЬ И ФОТО: Подготовь 4 визуала: 1-й — живая тематическая иллюстрация `flux_photo` (1080x1080) по теме поста с позитивным описанием на английском в `flux_scene` (studio desk, natural window daylight, documentary editorial photography; без роботов, неона, киберпанка и 3D-рендера), и 3 информационные карточки `vk_carousel` (1080x1080) с тезисами и шагами.
"""
