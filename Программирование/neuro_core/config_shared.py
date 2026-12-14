"""Shared configuration, cross-platform paths, brand tokens, and model cascade."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

from dotenv import load_dotenv

# Dynamic cross-platform paths relative to this file
NEURO_CORE_DIR: Path = Path(__file__).resolve().parent
PROGRAMMING_DIR: Path = NEURO_CORE_DIR.parent
REPO_ROOT: Path = PROGRAMMING_DIR.parent
DATA_DIR: Path = NEURO_CORE_DIR / "data"
DEFAULT_TOPIC_MEMORY_PATH: Path = DATA_DIR / "topic_memory.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)


def load_project_env(extra_env_paths: Iterable[Path] | None = None) -> None:
    """Load environment variables from optional explicit .env paths and default dotenv."""
    if extra_env_paths:
        for env_path in extra_env_paths:
            if env_path and Path(env_path).is_file():
                load_dotenv(env_path, override=False)
    load_dotenv(override=False)


# Brand & channel identity («НейроСети 2026»)
BRAND_NAME: str = "НейроСети 2026"
BRAND_TAGLINE: str = "Практика ИИ, автоматизация и промпты"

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

# Lead-magnet bot username can be overridden via env (empty/whitespace falls back cleanly)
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

# Gemini model cascades (verified live models on user's GEMINI_API_KEY)
EDITORIAL_PRO_MODELS: tuple[str, ...] = (
    "gemini-4-hydrogen",
    "gemini-4-carbon",
    "gemini-3.1-pro-preview",
    "gemini-pro-latest",
    "gemini-2.5-pro",
)
EDITORIAL_FLASH_MODELS: tuple[str, ...] = (
    "gemini-4-carbon",
    "gemini-3.8-flash",
    "gemini-3-flash-preview",
    "gemini-flash-latest",
)
VISION_MODELS: tuple[str, ...] = (
    "gemini-3.8-flash",
    "gemini-4-carbon",
    "gemini-4-hydrogen",
    "gemini-3-flash-preview",
    "gemini-flash-latest",
)
GEMINI_IMAGE_MODELS: tuple[str, ...] = (
    "gemini-3-pro-image",
    "gemini-3.1-flash-image",
    "gemini-nano-banana-3",
)

DEFAULT_PRO_MODEL: str = EDITORIAL_PRO_MODELS[0]
DEFAULT_FLASH_MODEL: str = EDITORIAL_FLASH_MODELS[0]
DEFAULT_LITE_MODEL: str = "gemini-3.1-flash-lite"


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
    """Return ordered Gemini model cascade: all Pro models first, then Flash fallbacks."""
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


# Curated RSS feeds for AI/Tech scouting
CURATED_AI_RSS_FEEDS: list[dict[str, str]] = [
    {
        "name": "Habr AI",
        "url": "https://habr.com/ru/rss/hub/artificial_intelligence/all/?fl=ru",
        "lang": "ru",
    },
    {
        "name": "TechCrunch AI",
        "url": "https://techcrunch.com/category/artificial-intelligence/feed/",
        "lang": "en",
    },
    {
        "name": "VentureBeat AI",
        "url": "https://venturebeat.com/category/ai/feed/",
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

# Design system tokens (Linear / Vercel / Habr Pro)
DESIGN_PALETTES: dict[str, dict[str, str]] = {
    "dark": {
        "canvas": "#0F1115",
        "surface": "#161A22",
        "surface_alt": "#1D222D",
        "border": "#262C38",
        "text": "#F3F4F6",
        "muted": "#9CA3AF",
        "accent": "#3B82F6",
        "accent_alt": "#10B981",
        "code_bg": "#0B0D11",
    },
    "light": {
        "canvas": "#F8FAFC",
        "surface": "#FFFFFF",
        "surface_alt": "#F1F5F9",
        "border": "#E2E8F0",
        "text": "#0F172A",
        "muted": "#475569",
        "accent": "#2563EB",
        "accent_alt": "#059669",
        "code_bg": "#F1F5F9",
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
)

BANNED_HYPE_PHRASES: tuple[str, ...] = (
    "в 2026 году нейросети изменили всё",
    "революционный прорыв века",
    "эта нейросеть перевернет вашу жизнь",
    "вы не поверите",
    "секретная кнопка бабло",
    "заменить штат сотрудников одной нейросетью",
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


def get_env(name: str, *aliases: str, default: str | None = None) -> str | None:
    """Fetch first non-empty environment variable among name and aliases."""
    for key in (name, *aliases):
        val = os.getenv(key)
        if val is not None and val.strip() != "":
            return val.strip()
    return default
