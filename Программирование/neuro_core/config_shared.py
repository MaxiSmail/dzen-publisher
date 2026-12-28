"""Shared configuration, cross-platform paths, brand tokens, rubrics, and model cascades for «НейроСети 2027»."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Iterable

from dotenv import load_dotenv

# Dynamic cross-platform paths relative to this file
NEURO_CORE_DIR: Path = Path(__file__).resolve().parent
PROGRAMMING_DIR: Path = NEURO_CORE_DIR.parent
REPO_ROOT: Path = PROGRAMMING_DIR.parent
DATA_DIR: Path = NEURO_CORE_DIR / "data"
DEFAULT_TOPIC_MEMORY_PATH: Path = DATA_DIR / "topic_memory.json"
SYNC_ISSUE_PATH: Path = DATA_DIR / "latest_issue.json"
PDF_GUIDES_DIR: Path = DATA_DIR / "pdf_guides"

DATA_DIR.mkdir(parents=True, exist_ok=True)
PDF_GUIDES_DIR.mkdir(parents=True, exist_ok=True)


def load_project_env(extra_env_paths: Iterable[Path] | None = None) -> None:
    """Load environment variables from optional explicit .env paths and default dotenv."""
    if extra_env_paths:
        for env_path in extra_env_paths:
            if env_path and Path(env_path).is_file():
                load_dotenv(env_path, override=False)
    load_dotenv(override=False)


def get_current_year() -> int:
    """Return active editorial year (2027+ dynamically)."""
    return max(datetime.now().year, 2027)


# Brand & channel identity («НейроСети 2027»)
CURRENT_YEAR: int = get_current_year()
BRAND_NAME: str = f"НейроСети {CURRENT_YEAR}"
BRAND_TAGLINE: str = "Личная практика ИИ для работы и жизни"

# Active channel handles & URLs (kept unchanged for existing subscribers)
TELEGRAM_CHANNEL: str = "@neuro_tech2026"
TELEGRAM_URL: str = "https://t.me/neuro_tech2026"
TELEGRAM_CONTACT: str = "@Maks61921"
TELEGRAM_ADMIN_CHAT_ID_DEFAULT: str = "414089790"

VK_GROUP_ID_DEFAULT: str = "237303605"
VK_HANDLE: str = "vk.com/neuro_tech2026"
VK_URL: str = "https://vk.com/neuro_tech2026"

DZEN_STUDIO_ID: str = "623c51ed88b1104ddc4eb738"
DZEN_HANDLE: str = "dzen.ru/neuro_hacks_ai"
DZEN_URL: str = "https://dzen.ru/neuro_hacks_ai"
DZEN_RSS_URL: str = f"https://dzen.ru/rss/id/{DZEN_STUDIO_ID}"

GITHUB_ACCOUNT: str = "MaxiSmail"
GITHUB_REPO_URL: str = "https://github.com/MaxiSmail/dzen-publisher"
GITHUB_CATALOG_URL: str = "https://github.com/MaxiSmail/neuro-prompts-catalog"

# Lead-magnet bot username kept for legacy fallback compatibility
TELEGRAM_LEAD_BOT_USERNAME: str = (
    (os.getenv("TELEGRAM_LEAD_BOT_USERNAME") or "").strip().lstrip("@") or "OtchetDzenBot"
)
TELEGRAM_LEAD_BOT_URL: str = f"https://t.me/{TELEGRAM_LEAD_BOT_USERNAME}?start=prompts2026"

CHANNEL_HANDLES: dict[str, str] = {
    "telegram": TELEGRAM_CHANNEL,
    "vk": VK_HANDLE,
    "dzen": DZEN_HANDLE,
    "video": VK_HANDLE,
}

# Verified Gemini text & vision cascades (real live models, no phantom IDs)
EDITORIAL_PRO_MODELS: tuple[str, ...] = (
    "gemini-2.5-pro",
    "gemini-2.5-flash",
    "gemini-pro-latest",
)
EDITORIAL_FLASH_MODELS: tuple[str, ...] = (
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-flash-latest",
)
VISION_MODELS: tuple[str, ...] = (
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-flash-latest",
)
GEMINI_IMAGE_MODELS: tuple[str, ...] = (
    "imagen-3.0-generate-002",
    "gemini-2.0-flash-exp-image-generation",
)

# High-quality Cloudflare Workers AI fallback models (verified live on Free Tier)
CLOUDFLARE_TEXT_MODELS: tuple[str, ...] = (
    "@cf/openai/gpt-oss-120b",
    "@cf/qwen/qwen3.8-27b",
    "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
)
CLOUDFLARE_IMAGE_MODELS: tuple[tuple[str, str], ...] = (
    ("@cf/leonardo/lucid-origin", "json"),
    ("@cf/black-forest-labs/flux-2-dev", "multipart"),
    ("@cf/leonardo/phoenix-1.0", "json"),
    ("@cf/black-forest-labs/flux-2-klein-9b", "multipart"),
)

DEFAULT_PRO_MODEL: str = EDITORIAL_PRO_MODELS[0]
DEFAULT_FLASH_MODEL: str = EDITORIAL_FLASH_MODELS[0]
DEFAULT_LITE_MODEL: str = "gemini-2.5-flash-lite"


def _dedupe_models(models: Iterable[str | None]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for model in models:
        clean = (model or "").strip()
        if clean and clean not in seen:
            seen.add(clean)
            result.append(clean)
    return result


def get_editorial_model_cascade() -> list[str]:
    """Return ordered Gemini model cascade: Pro models first, then Flash fallbacks."""
    env_primary = os.getenv("GEMINI_PRO_MODEL")
    return _dedupe_models([env_primary, *EDITORIAL_PRO_MODELS, *EDITORIAL_FLASH_MODELS])


def get_vision_model_cascade() -> list[str]:
    """Return ordered Gemini model cascade for fast Vision QA."""
    env_primary = os.getenv("GEMINI_VISION_MODEL")
    return _dedupe_models([env_primary, *VISION_MODELS])


def get_gemini_image_model_cascade() -> list[str]:
    """Return ordered Gemini model cascade for image generation fallback."""
    env_primary = os.getenv("GEMINI_IMAGE_MODEL")
    return _dedupe_models([env_primary, *GEMINI_IMAGE_MODELS])


# Broad-audience curated RSS feeds (practical AI tools, updates, real-world use cases — no raw GitHub spam)
CURATED_AI_RSS_FEEDS: list[dict[str, str]] = [
    {
        "name": "Habr AI",
        "url": "https://habr.com/ru/rss/hub/artificial_intelligence/all/?fl=ru",
        "lang": "ru",
    },
    {
        "name": "The Verge AI",
        "url": "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
        "lang": "en",
    },
    {
        "name": "TechCrunch AI",
        "url": "https://techcrunch.com/category/artificial-intelligence/feed/",
        "lang": "en",
    },
    {
        "name": "OpenAI News",
        "url": "https://openai.com/news/rss.xml",
        "lang": "en",
    },
    {
        "name": "Google AI Blog",
        "url": "https://blog.google/technology/ai/rss/",
        "lang": "en",
    },
]

# Weekly editorial rubricator (Mon / Wed / Fri / Sun synchronized ecosystem drops)
WEEKLY_RUBRICS: dict[str, dict[str, str]] = {
    "tool_review": {
        "label": "Разбор инструмента",
        "goal": "Разобрать свежий или популярный ИИ-инструмент глазами практика: что реально работает, где экономит часы, а где подводит и не стоит тратить время.",
        "tg_format": "photo",
        "vk_format": "single_image",
    },
    "workflow_case": {
        "label": "Рабочий сценарий + промпт",
        "goal": "Показать живой пошаговый кейс для работы, учёбы или бизнеса (документы, таблицы, письма, презентации, планирование) с готовым развёрнутым промптом для копирования.",
        "tg_format": "text",
        "vk_format": "carousel",
    },
    "comparison_mistakes": {
        "label": "Честное сравнение / разбор ошибок",
        "goal": "Сравнить два популярных подхода/инструмента в лоб на одной реальной задаче или разобрать 3–4 типичные ошибки, из-за которых нейросети выдают слабый шаблонный ответ.",
        "tg_format": "photo",
        "vk_format": "carousel",
    },
    "weekly_digest": {
        "label": "Выжимка недели",
        "goal": "Собрать 3–4 главные полезные находки и обновления недели, которые реально пригодятся обычному специалисту или предпринимателю, без информационного шума.",
        "tg_format": "text",
        "vk_format": "single_image",
    },
}

# Warm editorial magazine palettes (T—J / Kinfolk / Monocle vibe — clean, airy, human)
DESIGN_PALETTES: dict[str, dict[str, str]] = {
    "light": {
        "canvas": "#FBF9F5",
        "surface": "#FFFFFF",
        "surface_alt": "#F3EFE7",
        "border": "#E6DFD3",
        "text": "#18181B",
        "muted": "#57534E",
        "accent": "#C85A32",
        "accent_soft": "#FCECE5",
        "accent_alt": "#1E4E5F",
        "code_bg": "#F5F1E9",
    },
    "dark": {
        "canvas": "#151619",
        "surface": "#1E2025",
        "surface_alt": "#262930",
        "border": "#323640",
        "text": "#F5F2EB",
        "muted": "#A8A29E",
        "accent": "#E57A50",
        "accent_soft": "#2E221D",
        "accent_alt": "#5FA89A",
        "code_bg": "#111215",
    },
}

# Guardrail constants
BANNED_PROMPT_TOKENS: tuple[str, ...] = (
    "pollinations",
    "avoid:",
    "robot",
    "neon",
    "cyberpunk",
    "3d render",
    "hologram",
    "holographic",
    "glowing brain",
    "cgi",
    "brushed aluminum laptop",
    "ceramic coffee cup",
)

BANNED_HYPE_PHRASES: tuple[str, ...] = (
    "в 2026 году нейросети изменили всё",
    "в 2027 году нейросети изменили всё",
    "революционный прорыв века",
    "эта нейросеть перевернет вашу жизнь",
    "вы не поверите",
    "секретная кнопка бабло",
    "заменить штат сотрудников одной нейросетью",
    "раскрыть творческий потенциал",
    "усилить возможности команды",
    "мощный инструмент искусственного интеллекта",
)

BANNED_ESSAY_HEADINGS: tuple[str, ...] = (
    "введение",
    "заключение",
    "вывод",
    "выводы",
    "итог",
    "итоги",
    "примеры промптов",
)

COMMENT_BAIT_PHRASES: tuple[str, ...] = (
    "пишите в комментариях",
    "напишите в комментариях",
    "а что вы думаете",
    "а что думаете вы",
    "делитесь мнением",
    "делитесь опытом",
    "расскажите в комментариях",
    "как вам такой",
    "как вам новая",
    "жду ваши комментарии",
    "обсудим в комментариях",
)

TELEGRAM_CAPTION_MAX_LEN: int = 1024
TELEGRAM_TEXT_MAX_LEN: int = 3800


def get_env(name: str, *aliases: str, default: str | None = None) -> str | None:
    """Fetch first non-empty environment variable among name and aliases."""
    for key in (name, *aliases):
        val = os.getenv(key)
        if val is not None and val.strip() != "":
            return val.strip()
    return default
