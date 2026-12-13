"""Shared Pydantic data contracts for «НейроСети 2026»."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class ChannelType(str, Enum):
    DZEN = "dzen"
    TELEGRAM = "telegram"
    VK = "vk"
    VIDEO = "video"


class VisualKind(str, Enum):
    TG_CARD = "tg_card"
    VK_CAROUSEL = "vk_carousel"
    DZEN_DIAGRAM = "dzen_diagram"
    DZEN_COMPARISON = "dzen_comparison"
    DZEN_COVER = "dzen_cover"
    FLUX_PHOTO = "flux_photo"
    VIDEO_FRAME = "video_frame"


class ThemeMode(str, Enum):
    DARK = "dark"
    LIGHT = "light"


class TopicRecord(BaseModel):
    """Entry persisted in cross-channel topic_memory.json."""

    id: str
    url: str = ""
    title: str
    topic_key: str
    keywords: list[str] = Field(default_factory=list)
    channel: str = "shared"
    published_at: str = Field(default_factory=utc_now_iso)


class ScoutItem(BaseModel):
    """Normalized candidate trend/tool returned by Scout."""

    title: str
    url: str
    source: str
    summary: str = ""
    facts: list[str] = Field(default_factory=list)
    score: float = 0.0
    keywords: list[str] = Field(default_factory=list)
    published_at: str | None = None
    language: str = "ru"


class VisualSpec(BaseModel):
    """Specification for a rendered HTML/CSS card, diagram, carousel slide, or FLUX photo."""

    kind: VisualKind
    title: str
    subtitle: str = ""
    badge: str = "НейроСети 2026"
    theme: ThemeMode = ThemeMode.DARK
    bullets: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    code_snippet: str = ""
    comparison_rows: list[list[str]] = Field(default_factory=list)
    slide_index: int = 1
    slide_total: int = 1
    footer_cta: str = ""
    flux_scene: str = ""
    width: int = 1280
    height: int = 720
    extra: dict[str, Any] = Field(default_factory=dict)


class EditorialDraft(BaseModel):
    """Channel-tailored draft emitted by Pro Editor and verified by Critic/Validator."""

    channel: ChannelType
    title: str
    body: str
    assembled_text: str = ""
    tags: list[str] = Field(default_factory=list)
    source_url: str = ""
    source_title: str = ""
    topic_key: str = ""
    keywords: list[str] = Field(default_factory=list)
    image_prompt: str = ""
    visuals: list[VisualSpec] = Field(default_factory=list)
    poll_question: str = ""
    poll_options: list[str] = Field(default_factory=list)
    critic_notes: list[str] = Field(default_factory=list)
    model_used: str = ""


class ValidationResult(BaseModel):
    """Result returned by deterministic validator guards."""

    ok: bool
    violations: list[str] = Field(default_factory=list)
    sanitized_text: str = ""


class VisionResult(BaseModel):
    """Result returned by Vision QA gate."""

    passed: bool
    score: float = 1.0
    issues: list[str] = Field(default_factory=list)
    model_used: str = ""


class VideoSlide(BaseModel):
    """Single vertical frame + spoken narration segment for 9:16 video generation."""

    index: int
    kicker: str = ""
    headline: str
    body_points: list[str] = Field(default_factory=list)
    code_snippet: str = ""
    narration: str
    duration_sec: float = 5.0


class VideoScript(BaseModel):
    """Complete 9:16 vertical short video script."""

    title: str
    channel: str = "vk"
    slides: list[VideoSlide] = Field(default_factory=list)
    cta_line: str = "Промпты и шаблоны — в @neuro_tech2026"
    total_duration_sec: float = 20.0
