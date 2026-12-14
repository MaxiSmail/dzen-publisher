"""Tests for config_shared and topic_memory."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from neuro_core.config_shared import (
    BRAND_NAME,
    DEFAULT_PRO_MODEL,
    DZEN_HANDLE,
    NEURO_CORE_DIR,
    TELEGRAM_CHANNEL,
    VK_HANDLE,
    get_editorial_model_cascade,
    get_gemini_image_model_cascade,
    get_vision_model_cascade,
)
from neuro_core.topic_memory import TopicMemory, normalize_url


def test_shared_paths_and_brand_tokens(monkeypatch) -> None:
    assert NEURO_CORE_DIR.is_dir()
    assert (NEURO_CORE_DIR / "models.py").is_file()
    assert BRAND_NAME == "НейроСети 2026"
    assert TELEGRAM_CHANNEL == "@neuro_tech2026"
    assert VK_HANDLE == "vk.com/neuro_tech2026"
    assert DZEN_HANDLE == "dzen.ru/neuro_hacks_ai"

    monkeypatch.delenv("GEMINI_PRO_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_VISION_MODEL", raising=False)
    assert DEFAULT_PRO_MODEL == "gemini-4-hydrogen"
    cascade = get_editorial_model_cascade()
    assert cascade == [
        "gemini-4-hydrogen",
        "gemini-4-carbon",
        "gemini-3.1-pro-preview",
        "gemini-pro-latest",
        "gemini-2.5-pro",
        "gemini-3.8-flash",
        "gemini-3-flash-preview",
        "gemini-flash-latest",
    ]
    assert all("flash-lite" not in m for m in cascade)
    assert get_vision_model_cascade() == [
        "gemini-3.8-flash",
        "gemini-4-carbon",
        "gemini-4-hydrogen",
        "gemini-3-flash-preview",
        "gemini-flash-latest",
    ]
    assert get_gemini_image_model_cascade() == [
        "gemini-3-pro-image",
        "gemini-3.1-flash-image",
        "gemini-nano-banana-3",
    ]

    monkeypatch.setenv("GEMINI_PRO_MODEL", "custom-pro-model")
    assert get_editorial_model_cascade()[0] == "custom-pro-model"


def test_empty_telegram_lead_bot_username_falls_back(monkeypatch) -> None:
    import importlib
    import neuro_core.config_shared as config_shared

    try:
        monkeypatch.setenv("TELEGRAM_LEAD_BOT_USERNAME", "")
        importlib.reload(config_shared)
        assert config_shared.TELEGRAM_LEAD_BOT_USERNAME == "OtchetDzenBot"
        assert config_shared.TELEGRAM_LEAD_BOT_URL == "https://t.me/OtchetDzenBot?start=prompts2026"

        monkeypatch.setenv("TELEGRAM_LEAD_BOT_USERNAME", "   @  ")
        importlib.reload(config_shared)
        assert config_shared.TELEGRAM_LEAD_BOT_USERNAME == "OtchetDzenBot"

        monkeypatch.setenv("TELEGRAM_LEAD_BOT_USERNAME", "@custom_neuro_bot")
        importlib.reload(config_shared)
        assert config_shared.TELEGRAM_LEAD_BOT_USERNAME == "custom_neuro_bot"
        assert config_shared.TELEGRAM_LEAD_BOT_URL == "https://t.me/custom_neuro_bot?start=prompts2026"
    finally:
        monkeypatch.delenv("TELEGRAM_LEAD_BOT_USERNAME", raising=False)
        importlib.reload(config_shared)


def test_normalize_url_strips_utm_and_fragment() -> None:
    u1 = "https://habr.com/ru/articles/1107022/?utm_campaign=1107022&utm_source=habrahabr&utm_medium=rss#comments"
    u2 = "https://habr.com/ru/articles/1107022"
    assert normalize_url(u1) == normalize_url(u2)


def test_topic_memory_deduplication_and_window(tmp_path: Path) -> None:
    mem_path = tmp_path / "topic_memory.json"
    mem = TopicMemory(mem_path)
    now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)

    mem.record(
        title="Model Context Protocol: единый стандарт подключения ИИ-агентов",
        url="https://example.com/mcp-guide?utm_source=rss",
        keywords=["mcp", "agents", "llm"],
        channel="telegram",
        published_at=(now - timedelta(days=3)).isoformat(),
    )

    # Exact URL match (with different tracking query)
    is_dup, reason = mem.is_duplicate(
        candidate_url="https://example.com/mcp-guide",
        candidate_title="Совершенно другой заголовок",
        now=now,
    )
    assert is_dup and "exact_url_match" in reason

    # Similar title within 30 days
    is_dup, reason = mem.is_duplicate(
        candidate_url="https://other.example.com/post-2",
        candidate_title="Model Context Protocol: стандарт подключения ИИ-агентов к базам",
        keywords=["mcp", "agents"],
        window_days=30,
        now=now,
    )
    assert is_dup

    # Old record outside window_days (new URL, old title) -> allowed
    mem_old = TopicMemory(tmp_path / "mem_old.json")
    mem_old.record(
        title="Локальный запуск Ollama и Llama в продакшене",
        url="https://example.com/old",
        keywords=["ollama", "local"],
        published_at=(now - timedelta(days=45)).isoformat(),
    )
    is_dup_old, _ = mem_old.is_duplicate(
        candidate_url="https://example.com/new-ollama",
        candidate_title="Локальный запуск Ollama и Llama в продакшене",
        keywords=["ollama", "local"],
        window_days=30,
        now=now,
    )
    assert not is_dup_old


def test_ingest_legacy_posted_history_and_dzen_archive(tmp_path: Path) -> None:
    legacy_file = tmp_path / "posted_history.json"
    legacy_file.write_text(
        json.dumps(
            [
                "https://habr.com/ru/articles/1107022/?utm_source=habrahabr",
                {"url": "https://example.com/tool", "title": "Новый CLI инструмент для агентов", "tags": ["cli", "ai"]},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    archive_dir = tmp_path / "archive"
    archive_dir.mkdir()
    (archive_dir / "post_20261108_231257.json").write_text(
        json.dumps(
            {
                "timestamp": "20261108_231257",
                "article": {
                    "title": "Практический пайплайн RAG на Python",
                    "tags": ["rag", "python"],
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    mem = TopicMemory(tmp_path / "topic_memory.json")
    added_legacy = mem.ingest_legacy_posted_history(legacy_file, channel="vk")
    added_dzen = mem.ingest_dzen_archive(archive_dir)

    assert added_legacy == 2
    assert added_dzen == 1
    assert len(mem.records) == 3
    # Re-ingesting should be idempotent
    assert mem.ingest_legacy_posted_history(legacy_file, channel="vk") == 0
    assert mem.ingest_dzen_archive(archive_dir) == 0


def test_topic_memory_exclude_channels_for_cross_adaptation(tmp_path: Path) -> None:
    mem = TopicMemory(tmp_path / "mem.json")
    mem.record(
        title="Model Context Protocol: подключение к SQL-базам",
        url="https://dzen.ru/a/123",
        keywords=["mcp", "sql"],
        channel="dzen",
    )
    # Without exclusion, same title is flagged as duplicate
    is_dup, _ = mem.is_duplicate(candidate_title="Model Context Protocol: подключение к SQL-базам", keywords=["mcp", "sql"])
    assert is_dup

    # Excluding 'dzen' allows adapting the Dzen article to VK
    is_dup_excl, _ = mem.is_duplicate(
        candidate_title="Model Context Protocol: подключение к SQL-базам",
        keywords=["mcp", "sql"],
        exclude_channels=["DZEN"],
    )
    assert not is_dup_excl

    # Once recorded on VK, excluding 'dzen' still blocks duplicate on VK
    mem.record(
        title="Model Context Protocol: подключение к SQL-базам",
        url="https://vk.com/wall-1_2",
        keywords=["mcp", "sql"],
        channel="vk",
    )
    is_dup_vk, _ = mem.is_duplicate(
        candidate_title="Model Context Protocol: подключение к SQL-базам",
        keywords=["mcp", "sql"],
        exclude_channels=["dzen"],
    )
    assert is_dup_vk
