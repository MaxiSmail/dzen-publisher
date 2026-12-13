"""Black-box acceptance tests for M1 (neuro_core editorial, visuals, and 9:16 video)."""

from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from neuro_core.art_director import ArtDirector, build_clean_flux_prompt
from neuro_core.config_shared import (
    get_editorial_model_cascade,
    get_gemini_image_model_cascade,
    get_vision_model_cascade,
)
from neuro_core.editorial import EditorialError, EditorialPipeline, parse_dzen_blocks
from neuro_core.models import (
    ChannelType,
    EditorialDraft,
    ScoutItem,
    ThemeMode,
    VisionResult,
    VisualKind,
    VisualSpec,
)
from neuro_core.scout import Scout
from neuro_core.topic_memory import TopicMemory
from neuro_core.validator import (
    assemble_telegram_caption,
    check_no_closing_question,
    check_telegram_html_budget,
    sanitize_dzen_markdown_links,
    validate_draft,
)
from neuro_core.video_engine import build_default_video_script, render_vertical_video, resolve_ffmpeg_exe
from neuro_core.vision_gate import verify_visual


def _fake_png_bytes(width: int = 1280, height: int = 720) -> bytes:
    """Create valid high-variance PNG bytes (>10KB) in memory for mocked image APIs."""
    import io

    img = Image.new("RGB", (width, height))
    pixels = img.load()
    for y in range(0, height, 4):
        for x in range(0, width, 4):
            r = (x * 7 + y * 3) % 256
            g = (x * 5 + y * 11) % 256
            b = (x * 13 + y * 2) % 256
            for dy in range(min(4, height - y)):
                for dx in range(min(4, width - x)):
                    pixels[x + dx, y + dy] = (r, g, b)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class _FakeHTTPResponse:
    def __init__(
        self,
        *,
        text: str = "",
        json_data: dict | None = None,
        content: bytes = b"",
        headers: dict[str, str] | None = None,
        status_code: int = 200,
    ) -> None:
        self.text = text
        self._json = json_data
        self.content = content
        self.headers = headers or {}
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> dict:
        if self._json is None:
            raise ValueError("No JSON payload")
        return self._json


class _FakeHTTPSession:
    def __init__(self, get_routes: dict[str, _FakeHTTPResponse] | None = None, post_fn=None) -> None:
        self.get_routes = get_routes or {}
        self.post_fn = post_fn
        self.post_calls: list[dict] = []

    def get(self, url: str, **kwargs) -> _FakeHTTPResponse:
        for needle, resp in self.get_routes.items():
            if needle in url:
                return resp
        return _FakeHTTPResponse(status_code=404)

    def post(self, url: str, **kwargs) -> _FakeHTTPResponse:
        self.post_calls.append({"url": url, "kwargs": kwargs})
        if self.post_fn:
            return self.post_fn(url, **kwargs)
        return _FakeHTTPResponse(status_code=404)


def test_topic_memory_cross_channel_deduplication_and_persistence(tmp_path: Path) -> None:
    mem_path = tmp_path / "topic_memory.json"
    memory = TopicMemory(mem_path)

    now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
    memory.record(
        title="Настройка MCP-сервера для локального агента на Python",
        url="https://example.com/articles/mcp-python-agent?utm_source=dzen&fbclid=abc",
        keywords=["mcp", "python", "agent"],
        channel="dzen",
        published_at=(now - timedelta(days=2)).isoformat(),
    )

    # Reload from disk to verify persistence across channels
    reloaded = TopicMemory(mem_path)

    # 1. Exact URL match ignoring UTM tracking parameters
    dup_url, reason_url = reloaded.is_duplicate(
        candidate_url="https://example.com/articles/mcp-python-agent/",
        candidate_title="Совершенно другой заголовок",
        now=now,
    )
    assert dup_url is True
    assert "exact_url_match" in reason_url

    # 2. Near-duplicate title across another channel (e.g. TG/VK)
    dup_title, _ = reloaded.is_duplicate(
        candidate_url="https://other.example.org/post-42",
        candidate_title="Настройка MCP-сервера для локального агента Python",
        keywords=["mcp", "python"],
        now=now,
    )
    assert dup_title is True

    # 3. Distinct topic is allowed
    dup_fresh, _ = reloaded.is_duplicate(
        candidate_url="https://example.com/articles/flux-controlnet-guide",
        candidate_title="Автоматическая проверка верстки карточек через Vision API",
        keywords=["vision", "playwright", "qa"],
        now=now,
    )
    assert dup_fresh is False

    # 4. Same title outside 30-day window (with different URL) is allowed
    dup_old, _ = reloaded.is_duplicate(
        candidate_url="https://example.com/articles/mcp-python-agent-v2",
        candidate_title="Настройка MCP-сервера для локального агента на Python",
        keywords=["mcp", "python", "agent"],
        window_days=30,
        now=now + timedelta(days=45),
    )
    assert dup_old is False


def test_scout_multi_source_ranking_and_dedup_offline(tmp_path: Path) -> None:
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    old_rfc = "Tue, 01 Dec 2026 10:00:00 GMT"

    habr_rss = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Habr AI</title>
      <item>
        <title>Already Published Topic About Old Tool</title>
        <link>https://habr.com/ru/articles/100/?utm_source=rss</link>
        <description>Пайплайн автоматизации на Python и LLM.</description>
        <pubDate>{old_rfc}</pubDate>
      </item>
      <item>
        <title>Знаменитость обсуждает слухи про акции и IPO</title>
        <link>https://habr.com/ru/articles/101/</link>
        <description>Celebrity drama and stock price ipo rumor without tools.</description>
        <pubDate>{old_rfc}</pubDate>
      </item>
    </channel></rss>"""

    ph_rss = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Product Hunt</title>
      <item>
        <title>FlowAgent CLI</title>
        <link>https://www.producthunt.com/posts/flowagent-cli</link>
        <description>Open-source AI agent workflow runner with MCP and Python SDK.</description>
        <pubDate>Sun, 13 Dec 2026 09:00:00 GMT</pubDate>
      </item>
      <item>
        <title>Coffee Mug Tracker</title>
        <link>https://www.producthunt.com/posts/coffee-mug</link>
        <description>Track your morning espresso cups and brew timer.</description>
        <pubDate>Sun, 13 Dec 2026 09:00:00 GMT</pubDate>
      </item>
    </rss>"""

    gh_json = {
        "items": [
            {
                "full_name": "acme-ai/mcp-workflow-cli",
                "html_url": "https://github.com/acme-ai/mcp-workflow-cli",
                "description": "Production AI agent automation CLI with MCP server, RAG benchmark and Docker support",
                "stargazers_count": 4200,
                "language": "Python",
                "topics": ["ai", "agent", "mcp", "automation", "llm"],
                "pushed_at": now_iso,
            }
        ]
    }
    hn_json = {
        "hits": [
            {
                "title": "Benchmarks for local LLM JSON schema extraction",
                "url": "https://news.ycombinator.com/item?id=999999",
                "points": 320,
                "num_comments": 84,
                "created_at": now_iso,
                "objectID": "999999",
            }
        ]
    }

    memory = TopicMemory(tmp_path / "memory.json")
    memory.record(
        title="Already Published Topic About Old Tool",
        url="https://habr.com/ru/articles/100/",
        channel="telegram",
    )

    session = _FakeHTTPSession(
        get_routes={
            "habr.com": _FakeHTTPResponse(text=habr_rss),
            "api.github.com": _FakeHTTPResponse(json_data=gh_json),
            "hn.algolia.com": _FakeHTTPResponse(json_data=hn_json),
            "producthunt.com": _FakeHTTPResponse(text=ph_rss),
        }
    )

    scout = Scout(topic_memory=memory, http_session=session)
    items = scout.discover(limit=5, deduplicate=True)

    urls = [item.url for item in items]
    sources = {item.source for item in items}

    assert "https://habr.com/ru/articles/100/" not in urls
    assert "https://www.producthunt.com/posts/coffee-mug" not in urls
    assert "github" in sources
    assert "hacker_news" in sources
    assert "product_hunt" in sources
    # High-star practical GitHub AI/MCP tool should outrank fluff stock-rumor post
    assert items[0].source == "github"
    assert items[0].facts
    assert items[0].score > items[-1].score


def _sample_scout_item() -> ScoutItem:
    return ScoutItem(
        title="acme-ai/mcp-workflow-cli: оркестратор ИИ-агентов с жёсткой JSON-валидацией",
        url="https://github.com/acme-ai/mcp-workflow-cli",
        source="github",
        summary="Open-source Python CLI для запуска многошаговых LLM-пайплайнов через MCP.",
        facts=[
            "Репозиторий acme-ai/mcp-workflow-cli на GitHub (4200 звёзд, язык Python).",
            "Поддерживает строгую валидацию JSON-схемы и retry при сбое шага.",
        ],
        keywords=["python", "mcp", "agent", "cli"],
        score=82.5,
    )


def test_editorial_critic_and_validator_revision_across_channels(tmp_path: Path) -> None:
    memory = TopicMemory(tmp_path / "memory.json")
    item = _sample_scout_item()

    # 1. Dzen: first draft has markdown link + closing question; revision fixes both cleanly
    dzen_body_bad = (
        "## Зачем разделять шаги пайплайна\n\n"
        + ("Практический разбор архитектуры на базе acme-ai/mcp-workflow-cli с проверкой схемы данных и повторными запусками. " * 26)
        + "\n\n[[VISUAL_1]]\n\n"
        + "[PROMPT]\nРоль: инженер. Задача: проверь JSON-схему.\n[/PROMPT]\n\n"
        + "Подробности в [Telegram-канале](https://t.me/neuro_tech2026).\n\n"
        + "А что вы думаете об этом инструменте?"
    )
    dzen_body_good = (
        "## Зачем разделять шаги пайплайна\n\n"
        + ("Практический разбор архитектуры на базе acme-ai/mcp-workflow-cli с проверкой схемы данных и повторными запусками. " * 26)
        + "\n\n[[VISUAL_1]]\n\n"
        + "[PROMPT]\nРоль: инженер. Задача: проверь JSON-схему.\n[/PROMPT]\n\n"
        + "Подробности и шаблоны доступны в Telegram-канале @neuro_tech2026: https://t.me/neuro_tech2026."
    )

    call_log: list[str] = []

    def fake_dzen_llm(model: str, system_prompt: str, user_prompt: str) -> str:
        call_log.append(model)
        if "Критик и Факт-чекер" in system_prompt:
            return json.dumps({"approved": True, "issues": []}, ensure_ascii=False)
        if len([c for c in call_log]) == 1:
            return json.dumps({"title": "Разбор mcp-workflow-cli", "body": dzen_body_bad, "tags": ["python", "mcp"]}, ensure_ascii=False)
        return json.dumps({"title": "Разбор mcp-workflow-cli", "body": dzen_body_good, "tags": ["python", "mcp"]}, ensure_ascii=False)

    pipe = EditorialPipeline(topic_memory=memory, llm_fn=fake_dzen_llm, max_revisions=2)
    dzen_draft = pipe.generate(item, ChannelType.DZEN)
    assert dzen_draft.channel == ChannelType.DZEN
    assert not re.search(r"\[[^\]]+\]\(https?://[^)]+\)", dzen_draft.assembled_text)
    assert not dzen_draft.assembled_text.rstrip().endswith("?")
    assert len(dzen_draft.visuals) >= 2
    assert validate_draft(dzen_draft).ok is True

    # Verify parse_dzen_blocks strips raw markers cleanly for publisher.py
    blocks = parse_dzen_blocks(dzen_draft.assembled_text)
    block_types = {b["type"] for b in blocks}
    assert {"heading", "paragraph", "prompt", "visual"}.issubset(block_types)

    # 2. VK: reject HTML / >>> / CAPS abuse on attempt 1, succeed after revision
    vk_bad = (
        "<b>ЗАГОЛОВОК КАПСОМ ДЛЯ ПРОВЕРКИ СПАМА</b>\n\n"
        ">>> Роль: инженер.\n"
        + ("Инструмент acme-ai/mcp-workflow-cli позволяет запускать шаги с валидацией. " * 15)
        + "\n\nДелитесь опытом в комментариях?"
    )
    vk_good = (
        "Практический запуск acme-ai/mcp-workflow-cli в Python\n\n"
        + ("Инструмент acme-ai/mcp-workflow-cli помогает разделять парсинг и LLM-шаги с проверкой JSON-схемы на каждом этапе. " * 12)
        + "\n\nПромпт:\n  Роль: инженер автоматизации.\n  Задача: проверь структуру ответа по схеме и верни список ошибок.\n\n"
        "Каталог шаблонов и бот выдачи паков: https://t.me/neuro_tech2026_bot?start=prompts2026"
    )
    vk_step = {"editor_calls": 0}

    def fake_vk_llm(model: str, system_prompt: str, user_prompt: str) -> str:
        if "Критик и Факт-чекер" in system_prompt:
            return json.dumps({"approved": True, "issues": []})
        vk_step["editor_calls"] += 1
        body = vk_bad if vk_step["editor_calls"] == 1 else vk_good
        return json.dumps(
            {
                "title": "Оркестратор агентов mcp-workflow-cli",
                "body": body,
                "tags": ["ии", "python"],
                "poll_question": "Какой формат валидации используете в работе?",
                "poll_options": ["JSON Schema", "Pydantic", "Регулярные выражения"],
            },
            ensure_ascii=False,
        )

    pipe_vk = EditorialPipeline(topic_memory=memory, llm_fn=fake_vk_llm, max_revisions=2)
    vk_draft = pipe_vk.generate(item, ChannelType.VK)
    assert vk_step["editor_calls"] == 2
    assert validate_draft(vk_draft).ok is True

    # 3. Telegram: enforce <= 1024 assembled caption and balanced HTML
    tg_body = (
        "<b>acme-ai/mcp-workflow-cli: предсказуемые агенты на Python</b>\n\n"
        "• Разделяет детерминированные шаги (парсинг, SQL, regex) и вызовы LLM.\n"
        "• Проверяет JSON-схему на каждом переходе и делает автоматический retry при сбое.\n"
        "• Работает через стандартный протокол MCP без самописных обёрток и лишних зависимостей.\n\n"
        "<code>Роль: инженер. Проверь JSON по схеме, выдели несоответствия типов и верни только исправленный объект.</code>\n\n"
        "Готовый пайплайн сокращает число повторных прогонов и экономит токены в ежедневной автоматизации процессов."
    )
    tg_step = {"critic_calls": 0}

    def fake_tg_llm(model: str, system_prompt: str, user_prompt: str) -> str:
        if "Критик и Факт-чекер" in system_prompt:
            tg_step["critic_calls"] += 1
            if tg_step["critic_calls"] == 1:
                return json.dumps({"approved": False, "issues": ["Уточни опору на факты репозитория."]})
            return json.dumps({"approved": True, "issues": []})
        return json.dumps({"title": "mcp-workflow-cli", "body": tg_body, "tags": ["mcp"]}, ensure_ascii=False)

    pipe_tg = EditorialPipeline(topic_memory=memory, llm_fn=fake_tg_llm, max_revisions=2)
    tg_draft = pipe_tg.generate(item, ChannelType.TELEGRAM)
    assert tg_step["critic_calls"] == 2
    assert len(tg_draft.assembled_text) <= 1024
    assert validate_draft(tg_draft).ok is True


def test_validator_rejects_all_r1_r5_violations_deterministically(monkeypatch: pytest.MonkeyPatch) -> None:
    # Closing question across channels (exercising assembled_text / CTA tail for Telegram too)
    for ch in (ChannelType.DZEN, ChannelType.VK, ChannelType.TELEGRAM):
        body_q = "Практический материал 2026 года без лишнего шума.\n\nКак вам такой подход?"
        assembled_q = (
            assemble_telegram_caption(
                body_q,
                source_url="https://example.com/post",
                cta_html='⚡ <a href="https://t.me/neuro_tech2026">НейроСети 2026</a> | 🎁 <a href="https://t.me/neuro_tech2026_bot?start=prompts2026">Промпты</a>',
            )
            if ch == ChannelType.TELEGRAM
            else body_q
        )
        bad_q = EditorialDraft(
            channel=ch,
            title="Тест",
            body=body_q,
            assembled_text=assembled_q,
        )
        res_q = validate_draft(bad_q, strict_length=False, sanitize=False)
        assert res_q.ok is False
        assert any("closing_question_detected" in v for v in res_q.violations)

    # Gate 2 regressions: trailing emoji after ?, penultimate sentence ?, and question before CTA tail
    assert check_no_closing_question("Пробовали уже? 🚀") == ["closing_question_detected"]
    assert check_no_closing_question("Разбор. Стоит ли внедрять? Вывод готов.") == ["closing_question_detected"]
    assert check_no_closing_question(
        "Практический разбор инструмента.\n\nПробовали уже?\n\n🔗 Источник\n\n⚡ НейроСети 2026 | 🎁 Промпты"
    ) == ["closing_question_detected"]

    # Gate 2 regression: assemble_telegram_caption enforces <= 1024 and escapes <v2> & safely
    overflow_body = (
        "<b>Обзор & тесты <v2></b>\n\n"
        + ("Инструмент проверяет входной JSON <v2> & корректно обрабатывает ошибки. " * 25)
    )
    safe_caption = assemble_telegram_caption(
        overflow_body,
        source_url="https://example.com/docs?v=2&ref=tg",
        cta_html='⚡ <a href="https://t.me/neuro_tech2026">НейроСети 2026</a> | 🎁 <a href="https://t.me/neuro_tech2026_bot?start=prompts2026">Промпты</a>',
        max_len=1024,
    )
    assert len(safe_caption) <= 1024
    assert check_telegram_html_budget(safe_caption, max_len=1024) == []
    assert "&lt;v2&gt;" in safe_caption or "v2" in safe_caption

    # Gate 2 regression: sanitize_dzen_markdown_links handles nested brackets
    nested_md = sanitize_dzen_markdown_links("См. [Документация [v2]](https://example.com/docs?a=1).")
    assert nested_md == "См. Документация [v2]: https://example.com/docs?a=1."

    # Gate 2 regression: live Gemini model cascades (Pro before Flash, no deprecated 2.5-flash in Vision)
    monkeypatch.delenv("GEMINI_PRO_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_VISION_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_IMAGE_MODEL", raising=False)
    ed_cascade = get_editorial_model_cascade()
    vis_cascade = get_vision_model_cascade()
    img_cascade = get_gemini_image_model_cascade()
    assert ed_cascade.index("gemini-3.1-pro-preview") < ed_cascade.index("gemini-3.8-flash")
    assert "gemini-2.5-flash" not in vis_cascade
    assert vis_cascade[0] == "gemini-3.8-flash"
    assert "gemini-3-pro-image" in img_cascade

    # Full EditorialPipeline must also reject TG draft when closing question is hidden before CTA tail
    def tg_question_llm(model: str, system_prompt: str, user_prompt: str) -> str:
        if "Критик" in system_prompt:
            return json.dumps({"approved": True, "issues": []})
        return json.dumps(
            {
                "title": "Скрытый вопрос",
                "body": "<b>Тест</b>\n\n" + ("Практический материал по шагам. " * 20) + "\n\nПробовали уже? 🚀",
                "tags": ["mcp"],
            },
            ensure_ascii=False,
        )

    tg_pipe = EditorialPipeline(llm_fn=tg_question_llm, max_revisions=0)
    with pytest.raises(EditorialError):
        tg_pipe.generate(_sample_scout_item(), ChannelType.TELEGRAM, strict_length=False)

    # Dzen raw markdown link when unsanitized
    dzen_md = EditorialDraft(
        channel=ChannelType.DZEN,
        title="Дзен статья",
        body="## Разбор\n\n[[VISUAL_1]]\n\n[PROMPT]Тест[/PROMPT]\n\nСсылка [канал](https://t.me/neuro_tech2026).",
        visuals=[
            VisualSpec(kind=VisualKind.DZEN_COVER, title="A"),
            VisualSpec(kind=VisualKind.DZEN_DIAGRAM, title="B"),
        ],
    )
    res_md = validate_draft(dzen_md, strict_length=False, sanitize=False)
    assert "dzen_markdown_links_forbidden" in res_md.violations

    # VK HTML, >>>, CAPS abuse
    vk_bad = EditorialDraft(
        channel=ChannelType.VK,
        title="ВК тест",
        body="<b>ВНИМАНИЕ</b> СРОЧНО СМОТРИТЕ ЭТОТ ПОЛНЫЙ РАЗБОР НЕЙРОСЕТИ\n>>> Промпт для всех",
    )
    res_vk = validate_draft(vk_bad, strict_length=False)
    assert "vk_html_tags_forbidden" in res_vk.violations
    assert "vk_triple_chevron_prefix_forbidden" in res_vk.violations
    assert any(v.startswith("vk_caps_abuse_ratio:") for v in res_vk.violations)

    # Telegram > 1024 final assembled caption & unbalanced HTML
    long_caption = assemble_telegram_caption("<b>Привет</b> " + ("слово " * 200), source_url="https://example.com")
    tg_long = EditorialDraft(
        channel=ChannelType.TELEGRAM,
        title="ТГ тест",
        body="<b>Незакрытый тег",
        assembled_text=long_caption + " <b>незакрыто",
    )
    res_tg = validate_draft(tg_long, strict_length=False)
    assert any(v.startswith("telegram_caption_too_long:") for v in res_tg.violations)
    assert any("unclosed_tag:<b>" in v for v in res_tg.violations)

    # Unrecoverable EditorialError after max revisions
    def stubborn_bad_llm(model: str, system_prompt: str, user_prompt: str) -> str:
        if "Критик" in system_prompt:
            return json.dumps({"approved": False, "issues": ["Выдуманная цифра 99%"]})
        return json.dumps({"title": "Заголовок", "body": "Текст с вопросом в конце?"})

    pipe = EditorialPipeline(llm_fn=stubborn_bad_llm, max_revisions=1)
    with pytest.raises(EditorialError):
        pipe.generate(_sample_scout_item(), ChannelType.TELEGRAM, strict_length=False)


def test_art_director_flux_hygiene_and_vision_gate_retry_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dirty = (
        "Clean studio desk with laptop, pollinations, robot faces, neon glow, cyberpunk, 3d render, "
        "Avoid: blurry text, hologram, glowing brain"
    )
    clean_prompt = build_clean_flux_prompt(dirty)
    lowered = clean_prompt.lower()
    for banned in ("pollinations", "avoid:", "robot", "neon", "cyberpunk", "3d render", "hologram", "glowing brain"):
        assert banned not in lowered

    monkeypatch.setenv("CF_ACCOUNT_ID", "acc-test")
    monkeypatch.setenv("CF_API_TOKEN", "tok-test")
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    valid_png = _fake_png_bytes()

    def post_cf(url: str, **kwargs) -> _FakeHTTPResponse:
        sent_prompt = kwargs["json"]["prompt"].lower()
        assert "pollinations" not in sent_prompt
        assert "avoid:" not in sent_prompt
        assert "robot" not in sent_prompt
        assert "neon" not in sent_prompt
        return _FakeHTTPResponse(content=valid_png, headers={"Content-Type": "image/png"})

    session = _FakeHTTPSession(post_fn=post_cf)

    # Vision Gate rejects all FLUX candidates (simulating defective AI images) -> must fall back cleanly to HTML cover
    vision_calls = {"count": 0}

    def rejecting_then_accepting_fallback(img_path: Path, context: str) -> VisionResult:
        vision_calls["count"] += 1
        if "fallback" in context.lower():
            return VisionResult(passed=True, score=0.95, issues=[], model_used="mock-vision")
        return VisionResult(passed=False, score=0.2, issues=["garbled_artifact"], model_used="mock-vision")

    director = ArtDirector(http_session=session, vision_fn=rejecting_then_accepting_fallback, max_retries=1)
    out_cover, backend = director.generate_16x9_cover(
        dirty,
        tmp_path / "cover.png",
        title_fallback="Архитектура MCP-агентов",
        use_remote_apis=True,
    )

    assert backend == "design-system-fallback"
    assert out_cover.is_file()
    assert out_cover.stat().st_size > 10_240
    with Image.open(out_cover) as img:
        assert img.size == (1280, 720)
    assert vision_calls["count"] >= 3  # 2 rejected FLUX attempts + 1 accepted fallback

    # Verify structural Vision Gate rejections directly
    tiny_file = tmp_path / "tiny.png"
    tiny_file.write_bytes(b"not-enough")
    assert verify_visual(tiny_file).passed is False

    blank_file = tmp_path / "blank.png"
    Image.new("RGB", (640, 360), (20, 20, 20)).save(blank_file)
    blank_res = verify_visual(blank_file)
    assert blank_res.passed is False
    assert any("blank_or_uniform_image" in issue for issue in blank_res.issues)


def test_video_engine_renders_9x16_mp4_with_audio_stream(tmp_path: Path) -> None:
    script = build_default_video_script(
        title="Автоматизация отчётов на Python и LLM",
        points=[
            "Сбор выгрузки из CRM по расписанию",
            "Агрегация метрик и поиск отклонений",
            "Отправка сводки без ручной правки",
        ],
        channel="vk",
    )
    # R5: no closing questions in any narration or slide
    for slide in script.slides:
        assert "?" not in slide.narration
        assert "?" not in slide.headline

    out_mp4 = tmp_path / "vertical_clip.mp4"
    meta = render_vertical_video(script, out_mp4, theme=ThemeMode.DARK, offline_tts=True)

    assert out_mp4.is_file()
    assert out_mp4.stat().st_size > 20_000
    assert meta["duration_sec"] > 0
    assert b"ftyp" in out_mp4.read_bytes()[:64]

    # Verify actual 1080x1920 video stream + audio stream via FFmpeg probe
    ffmpeg_exe = resolve_ffmpeg_exe()
    probe = subprocess.run(
        [str(ffmpeg_exe), "-i", str(out_mp4)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    stderr = probe.stderr or ""
    assert "Video:" in stderr
    assert "1080x1920" in stderr
    assert "Audio:" in stderr
    assert "aac" in stderr.lower()
