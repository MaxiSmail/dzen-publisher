"""Tests for multi-agent EditorialPipeline (model cascade, Critic/Validator revisions, Dzen blocks)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from neuro_core.editorial import EditorialError, EditorialPipeline, parse_dzen_blocks
from neuro_core.models import ChannelType, ScoutItem
from neuro_core.topic_memory import TopicMemory
from neuro_core.validator import check_no_closing_question


def _sample_scout() -> ScoutItem:
    return ScoutItem(
        title="MCP Server Toolkit 2026",
        url="https://github.com/example/mcp-toolkit",
        source="github",
        summary="Open-source toolkit for connecting LLMs to SQL databases safely.",
        facts=["Supports PostgreSQL read-only mode.", "Includes JSON schema validator."],
        keywords=["mcp", "sql", "agents"],
    )


def test_editorial_cascade_and_revision_loop(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_PRO_MODEL", raising=False)
    calls: list[tuple[str, str]] = []

    def mock_llm(model: str, system_prompt: str, user_prompt: str) -> str:
        calls.append((model, system_prompt[:30]))
        # Simulate all primary Pro models hitting 429/404 -> falls back to Flash only after trying all Pro models
        if model in (
            "gemini-3.1-pro-preview",
            "gemini-4-hydrogen",
            "gemini-4-carbon",
            "gemini-pro-latest",
            "gemini-2.5-pro",
        ):
            raise RuntimeError("429 RESOURCE_EXHAUSTED")

        # Critic call
        if "Критик и Факт-чекер" in system_prompt:
            return json.dumps({"approved": True, "issues": []})

        # Editor call #1: violates closing question + >>> in VK -> triggers revision
        if "revision_feedback\": []" in user_prompt:
            bad_vk = ("Практический разбор MCP-сервера для команд. " * 30) + "\n>>> Старый промпт\nА что думаете вы?"
            return json.dumps(
                {
                    "title": "MCP для баз данных",
                    "body": bad_vk,
                    "tags": ["mcp", "sql"],
                    "poll_question": "Используете MCP?",
                    "poll_options": ["Да", "Нет", "Планируем"],
                },
                ensure_ascii=False,
            )

        # Editor call #2 (revision): clean VK post
        good_vk = (
            "Как безопасно подключить нейросеть к PostgreSQL через MCP в 2026 году\n\n"
            + ("Разбираем пошаговый пайплайн с read-only доступом и проверкой JSON-схемы аргументов. " * 14)
            + "\n\nПромпт:\n  Вызови read-only инструмент перед ответом и не придумывай цифры.\n\n"
            "Чёткая изоляция прав устраняет риск утечки данных.\n"
            "Материалы в боте: https://t.me/neuro_tech2026_bot?start=prompts2026"
        )
        return json.dumps(
            {
                "title": "MCP для баз данных",
                "body": good_vk,
                "tags": ["mcp", "sql"],
                "poll_question": "Как вы подключаете ИИ к БД?",
                "poll_options": ["MCP-сервер", "Свой API", "Вручную"],
            },
            ensure_ascii=False,
        )

    mem = TopicMemory(tmp_path / "mem.json")
    pipeline = EditorialPipeline(topic_memory=mem, llm_fn=mock_llm, max_revisions=2)
    draft = pipeline.generate(_sample_scout(), ChannelType.VK)

    assert draft.model_used == "gemini-3.8-flash"
    assert ">>>" not in draft.assembled_text
    assert check_no_closing_question(draft.assembled_text) == []
    assert len(draft.visuals) >= 2
    pro_attempts = [m for m, _ in calls[:5]]
    assert pro_attempts == [
        "gemini-3.1-pro-preview",
        "gemini-4-hydrogen",
        "gemini-4-carbon",
        "gemini-pro-latest",
        "gemini-2.5-pro",
    ]


def test_editorial_raises_after_max_revisions(tmp_path: Path) -> None:
    def always_bad_llm(model: str, system_prompt: str, user_prompt: str) -> str:
        if "Критик" in system_prompt:
            return json.dumps({"approved": False, "issues": ["Неподтверждённый факт"]})
        return json.dumps(
            {
                "title": "Плохой пост",
                "body": "Короткий текст с вопросом?",
                "tags": ["ai"],
            },
            ensure_ascii=False,
        )

    pipeline = EditorialPipeline(topic_memory=TopicMemory(tmp_path / "m.json"), llm_fn=always_bad_llm, max_revisions=1)
    with pytest.raises(EditorialError):
        pipeline.generate(_sample_scout(), ChannelType.TELEGRAM)


def test_parse_dzen_blocks_cleanly() -> None:
    content = (
        "Введение к статье.\n\n"
        "## Первый шаг настройки\n\n"
        "Описание шага.\n\n"
        "[[VISUAL_1]]\n\n"
        "[PROMPT]\nСтрока 1\nСтрока 2\n[/PROMPT]\n\n"
        "Финальный вывод."
    )
    blocks = parse_dzen_blocks(content)
    types = [b["type"] for b in blocks]
    assert types == ["paragraph", "heading", "paragraph", "visual", "prompt", "paragraph"]
    assert blocks[1]["text"] == "Первый шаг настройки"
    assert blocks[3]["index"] == 1
    assert "Строка 1\nСтрока 2" == blocks[4]["text"]


def test_editorial_exclude_memory_channels_allows_dzen_to_vk_adaptation(tmp_path: Path) -> None:
    mem = TopicMemory(tmp_path / "mem.json")
    mem.record(
        title="MCP Server Toolkit 2026",
        url="https://dzen.ru/a/999",
        keywords=["mcp", "sql"],
        channel="dzen",
    )

    def mock_llm(model: str, system_prompt: str, user_prompt: str) -> str:
        if "Критик" in system_prompt:
            return json.dumps({"approved": True, "issues": []})
        good_vk = (
            "MCP Server Toolkit 2026\n\n"
            + ("Практический разбор безопасного подключения LLM к SQL через MCP-протокол. " * 16)
            + "\n\nПромпт:\n  Вызови read-only инструмент перед ответом.\n\n"
            "Чёткая изоляция прав устраняет риск утечки данных."
        )
        return json.dumps(
            {
                "title": "MCP Server Toolkit 2026",
                "body": good_vk,
                "tags": ["mcp", "sql"],
                "poll_question": "Какой способ интеграции используете?",
                "poll_options": ["MCP-сервер", "Свой API", "Вручную"],
            },
            ensure_ascii=False,
        )

    pipeline = EditorialPipeline(topic_memory=mem, llm_fn=mock_llm, max_revisions=0)
    # Without excluding 'dzen', Critic rejects as duplicate of Dzen topic
    with pytest.raises(EditorialError):
        pipeline.generate(_sample_scout(), ChannelType.VK)

    # With exclude_memory_channels=["dzen"], adaptation succeeds cleanly
    draft = pipeline.generate(_sample_scout(), ChannelType.VK, exclude_memory_channels=["dzen"])
    assert draft.title == "MCP Server Toolkit 2026"
    assert draft.critic_notes == []
