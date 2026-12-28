import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# Базовая директория проекта и подключение общего ядра neuro_core
BASE_DIR = Path(__file__).resolve().parent
PROGRAMMING_DIR = Path(__file__).resolve().parents[4] / "Программирование"
if str(PROGRAMMING_DIR) not in sys.path:
    sys.path.insert(0, str(PROGRAMMING_DIR))

load_dotenv(BASE_DIR / ".env")
load_dotenv()

from neuro_core.config_shared import (  # noqa: E402
    BRAND_NAME,
    CURRENT_YEAR,
    DEFAULT_TOPIC_MEMORY_PATH,
    DZEN_HANDLE,
    DZEN_STUDIO_ID,
    SYNC_ISSUE_PATH,
    TELEGRAM_CHANNEL,
    TELEGRAM_LEAD_BOT_USERNAME,
    TELEGRAM_URL,
    VK_URL,
)

BOT_USERNAME = (
    os.getenv("TELEGRAM_LEAD_BOT_USERNAME") or TELEGRAM_LEAD_BOT_USERNAME or "OtchetDzenBot"
).strip().lstrip("@") or "OtchetDzenBot"
TELEGRAM_LEAD_BOT_URL = f"https://t.me/{BOT_USERNAME}?start=prompts2026"

# API Ключи для Gemini и облачных генераторов
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
HF_TOKEN = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_TOKEN")
CF_ACCOUNT_ID = os.getenv("CF_ACCOUNT_ID") or os.getenv("CLOUDFLARE_ACCOUNT_ID")
CF_API_TOKEN = os.getenv("CF_API_TOKEN") or os.getenv("CLOUDFLARE_API_TOKEN")

# Идентификаторы канала Дзен
CHANNEL_ID = DZEN_STUDIO_ID
CHANNEL_SLUG = "neuro_hacks_ai"

# Папка для профиля браузера (сохранение авторизации)
USER_DATA_DIR = Path.home() / ".dzen_profile"

# Папки для временных изображений, архива постов и синхронизации выпуска
IMAGE_DIR = BASE_DIR / "temp_images"
ARCHIVE_DIR = BASE_DIR / "archive"
TOPIC_MEMORY_FILE = DEFAULT_TOPIC_MEMORY_PATH
LATEST_ISSUE_FILE = SYNC_ISSUE_PATH

IMAGE_DIR.mkdir(exist_ok=True)
ARCHIVE_DIR.mkdir(exist_ok=True)

# Базовые темы под широкую аудиторию («НейроСети 2027»)
TOPICS = [
    f"Честный разбор популярных ИИ-инструментов {CURRENT_YEAR} года для работы с документами, таблицами и текстами",
    "Как перевести повседневную офисную рутину на нейросети: пошаговый сценарий с готовым промптом",
    "Типичные ошибки в запросах к ChatGPT, Claude и Gemini, из-за которых ответы получаются водянистыми",
    "NotebookLM, Perplexity и нейропоиск на практике: где реально экономят время, а где ошибаются",
    "Как проверять договоры, отчёты, презентации и письма через нейросеть без риска утечки данных",
    "Сравнение бесплатных и платных возможностей главных нейросетей для обычного специалиста и бизнеса",
]

# Системная инструкция для Дзен-канала «НейроСети 2027»
SYSTEM_INSTRUCTION = f"""Ты — автор личного блога-практика «{BRAND_NAME}» ({DZEN_HANDLE}, текущий год: {CURRENT_YEAR}).
Пиши ОТ ПЕРВОГО ЛИЦА без упоминания своего имени для широкой аудитории (специалисты, менеджеры, предприниматели) — простым, живым русским языком, с честными плюсами и минусами.

Стиль и структура статьи для Дзена:
1. ЖИВОЙ ЗАХОД: Начинай с конкретной ситуации из работы/жизни, а не со школьного определения.
2. ЧИСТАЯ СТРУКТУРА:
   - Смысловые подзаголовки `## Заголовок` (запрещены рефератные «Введение», «Заключение», «Вывод», «Итоги»).
   - Развёрнутый рабочий промпт для копирования оборачивай в `[PROMPT]...[/PROMPT]`.
   - Вставь 2 маркера `[[VISUAL_1]]` и `[[VISUAL_2]]` на отдельных строках между разделами.
   - НИКАКИХ Markdown-ссылок `[текст](url)` и никаких упоминаний Telegram-ботов.
   - В конце органичный вывод от первого лица (без дешёвых вопросов читателям!) и переход в Telegram {TELEGRAM_CHANNEL} ({TELEGRAM_URL}) за короткой выжимкой и готовым промптом по этой же теме, а также упоминание сообщества ВК ({VK_URL}).
3. ДЛИНА: 3200–5200 символов плотного живого разбора без воды.
4. ИЛЛЮСТРАЦИЯ: `image_prompt` на английском — метафоричная журнальная иллюстрация (warm editorial magazine illustration / risograph, muted terracotta & slate blue on cream paper, zero text, no laptop/coffee/robot clichés).
"""
