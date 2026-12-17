import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# Базовая директория проекта и подключение общего ядра neuro_core
BASE_DIR = Path(__file__).resolve().parent
PROGRAMMING_DIR = Path(__file__).resolve().parents[4] / "Программирование"
if str(PROGRAMMING_DIR) not in sys.path:
    sys.path.insert(0, str(PROGRAMMING_DIR))

# Загружаем переменные окружения из .env
load_dotenv(BASE_DIR / ".env")
load_dotenv()

from neuro_core.config_shared import (  # noqa: E402
    BRAND_NAME,
    DEFAULT_TOPIC_MEMORY_PATH,
    DZEN_HANDLE,
    DZEN_STUDIO_ID,
    TELEGRAM_CHANNEL,
    TELEGRAM_LEAD_BOT_USERNAME,
    TELEGRAM_URL,
)

BOT_USERNAME = (
    os.getenv("TELEGRAM_LEAD_BOT_USERNAME") or TELEGRAM_LEAD_BOT_USERNAME or "OtchetDzenBot"
).strip().lstrip("@") or "OtchetDzenBot"
TELEGRAM_LEAD_BOT_URL = f"https://t.me/{BOT_USERNAME}?start=prompts2026"

# API Ключ для Gemini и облачных генераторов
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
HF_TOKEN = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_TOKEN")
CF_ACCOUNT_ID = os.getenv("CF_ACCOUNT_ID") or os.getenv("CLOUDFLARE_ACCOUNT_ID")
CF_API_TOKEN = os.getenv("CF_API_TOKEN") or os.getenv("CLOUDFLARE_API_TOKEN")

# Идентификаторы канала Дзен (из config_shared)
CHANNEL_ID = DZEN_STUDIO_ID
CHANNEL_SLUG = "neuro_hacks_ai"

# Папка для профиля браузера (сохранение авторизации)
USER_DATA_DIR = Path.home() / ".dzen_profile"

# Папки для временных изображений и архива постов
IMAGE_DIR = BASE_DIR / "temp_images"
ARCHIVE_DIR = BASE_DIR / "archive"
TOPIC_MEMORY_FILE = DEFAULT_TOPIC_MEMORY_PATH

IMAGE_DIR.mkdir(exist_ok=True)
ARCHIVE_DIR.mkdir(exist_ok=True)

# Темы для специализированного ИИ-канала (искусственный интеллект, нейросети, технологии)
TOPICS = [
    "Практический разбор свежих ИИ-инструментов и открытых моделей 2026 года: где они экономят часы работы",
    "Пошаговая автоматизация рабочих и бизнес-процессов с помощью ИИ-агентов, MCP и Python/n8n",
    "Сравнительный обзор бесплатных и облачных нейросетей 2026 года для текста, кода, аналитики и визуала",
    "Инженерия промптов на практике: системные шаблоны с проверяемым выходом для специалистов и бизнеса",
    "Внедрение автономных ИИ-пайплайнов в маркетинг, разработку, документооборот и ПТО",
    "Мультиагентные редакции и автопроверка фактов: как построить надёжный контент-контур без воды",
    "Инструменты терминала и IDE нового поколения: практические сценарии ускорения разработки в 2026 году",
    "Как бизнесу считать экономику ИИ-автоматизации: метрики качества, контроль ошибок и окупаемость",
]

# Системный промпт для Главного редактора / Директора ИИ-канала «НейроСети 2026»
SYSTEM_INSTRUCTION = f"""Ты — Главный редактор и инженер-практик канала «{BRAND_NAME}» ({DZEN_HANDLE}).
Текущий контекст года — СТРОГО 2026 ГОД.
Главная цель — вывести канал на стабильные дочитывания и 30 часов просмотра от подписчиков за 30 дней за счёт глубоких практических разборов без воды и хайпа.

Стиль и структура контента:
1. ПРАКТИЧЕСКАЯ ЦЕННОСТЬ: Давай конкретные пошаговые пайплайны, разборы инструментов, реальные сценарии и готовые промпты для копирования.
2. ЧИСТАЯ СТРУКТУРА ДЛЯ РЕДАКТОРА ДЗЕНА:
   - Подзаголовки разделов оформляй строкой `## Заголовок` в Title/Sentence case (без злоупотребления капсом).
   - Готовые промпты оборачивай строго в `[PROMPT]...[/PROMPT]`.
   - Вставь маркеры `[[VISUAL_1]]`, `[[VISUAL_2]]` и `[[VISUAL_3]]` на отдельных строках равномерно между разделами (текст → картинка → текст → картинка).
   - НИКАКИХ Markdown-ссылок вида `[текст](url)` — только чистый текст и голые URL, иначе редактор Дзена оставит квадратные скобки!
   - НИКАКИХ ссылок на Telegram-ботов (запрещено упоминать OtchetDzenBot или любые боты).
   - ПРИЗЫВ В TELEGRAM-КАНАЛ: В конце статьи вставь органичный блок без Markdown-ссылок:
     "Полезные шпаргалки, документы с готовыми промптами и короткие видео-разборы публикуем в нашем Telegram-канале {TELEGRAM_CHANNEL}: {TELEGRAM_URL}"
   - СТРОГО БЕЗ ВОПРОСОВ В КОНЦЕ: КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО задавать читателям вопросы в конце статьи или призывать писать комментарии. Завершай статью сильным практическим выводом и экспертным резюме.
3. ДЛИНА: Полноценный глубокий разбор от 3000 до 5500 символов.
4. ИЛЛЮСТРАЦИЯ: image_prompt должен содержать ТОЛЬКО позитивное описание документальной/архитектурной студийной фотографии на английском языке (natural window daylight, brushed aluminum laptop, printed notebook, clean studio desk, shallow depth of field).
"""
