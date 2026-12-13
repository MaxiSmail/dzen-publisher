"""Tests for multi-source Scout discovery, scoring, and deduplication."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from neuro_core.models import ScoutItem
from neuro_core.scout import Scout
from neuro_core.topic_memory import TopicMemory


class _FakeResponse:
    def __init__(self, text: str = "", json_data: dict | None = None, status_code: int = 200) -> None:
        self.text = text
        self._json = json_data
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> dict:
        assert self._json is not None
        return self._json


class _FakeSession:
    def __init__(self, now_iso: str) -> None:
        self.now_iso = now_iso

    def get(self, url: str, headers: dict | None = None, timeout: int = 10) -> _FakeResponse:
        if "habr.com" in url or "techcrunch.com" in url or "venturebeat.com" in url or "openai.com" in url or "blog.google" in url:
            rss = f"""<?xml version="1.0" encoding="UTF-8"?>
            <rss version="2.0"><channel><title>AI Feed</title>
            <item>
                <title>Практический MCP-коннектор для автоматизации PostgreSQL и Python-агентов</title>
                <link>https://habr.com/ru/articles/999001/</link>
                <description>Пошаговый гайд с примерами кода и бенчмарками.</description>
                <pubDate>Sun, 13 Dec 2026 09:00:00 GMT</pubDate>
            </item>
            </channel></rss>"""
            return _FakeResponse(text=rss)

        if "api.github.com" in url:
            return _FakeResponse(
                json_data={
                    "items": [
                        {
                            "full_name": "acme/mcp-sql-agent",
                            "html_url": "https://github.com/acme/mcp-sql-agent",
                            "description": "Open-source MCP workflow and CLI benchmark tool for local LLM agents",
                            "stargazers_count": 3200,
                            "language": "Python",
                            "topics": ["mcp", "agent", "cli"],
                            "pushed_at": self.now_iso,
                        }
                    ]
                }
            )

        if "hn.algolia.com" in url:
            return _FakeResponse(
                json_data={
                    "hits": [
                        {
                            "title": "Show HN: Lightweight local RAG benchmark CLI",
                            "url": "https://news.ycombinator.com/item?id=420001",
                            "points": 210,
                            "num_comments": 45,
                            "created_at": self.now_iso,
                        }
                    ]
                }
            )

        if "producthunt.com" in url:
            ph_rss = """<?xml version="1.0" encoding="UTF-8"?>
            <rss version="2.0"><channel><title>Product Hunt</title>
            <item>
                <title>FlowAgent Studio — AI Workflow Builder</title>
                <link>https://www.producthunt.com/posts/flowagent-studio</link>
                <description>Build automated LLM agent workflows in minutes.</description>
            </item>
            <item>
                <title>Coffee Mug Heater</title>
                <link>https://www.producthunt.com/posts/coffee-mug</link>
                <description>Hardware warmer for desks.</description>
            </item>
            </channel></rss>"""
            return _FakeResponse(text=ph_rss)

        raise AssertionError(f"Unexpected URL requested: {url}")


def test_scout_multi_source_and_dedup(tmp_path: Path) -> None:
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    mem = TopicMemory(tmp_path / "mem.json")
    # Pre-seed one duplicate URL so Scout filters it out
    mem.record(
        title="Old duplicate",
        url="https://www.producthunt.com/posts/flowagent-studio",
        channel="telegram",
    )

    scout = Scout(topic_memory=mem, http_session=_FakeSession(now_iso))
    results = scout.discover(
        limit=10,
        grounding_fn=lambda _hint: [
            ScoutItem(
                title="Grounded 2026 Tool",
                url="https://grounded.example.com/tool",
                source="gemini_grounding",
                summary="Benchmark workflow for agents",
                facts=["Supports MCP and Python SDK."],
                published_at=now_iso,
            )
        ],
    )

    sources = {r.source for r in results}
    urls = {r.url for r in results}
    assert "github" in sources
    assert "hacker_news" in sources
    assert "gemini_grounding" in sources
    assert any(s.startswith("rss:") for s in sources)
    # Product Hunt duplicate filtered out, and non-AI coffee mug filtered out
    assert "https://www.producthunt.com/posts/flowagent-studio" not in urls
    assert "https://www.producthunt.com/posts/coffee-mug" not in urls
    assert all(r.score > 0 for r in results)
