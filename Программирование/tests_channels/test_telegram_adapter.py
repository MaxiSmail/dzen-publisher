from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

from PIL import Image

from neuro_core.topic_memory import TopicMemory
from neuro_core.validator import check_no_closing_question, check_telegram_html_budget
from tests_channels.conftest import ChannelContext, TG_SCRIPTS


def test_telegram_scout_and_brain_budget(tmp_path):
    hist_file = tmp_path / "posted_history.json"
    hist_file.write_text(json.dumps(["https://example.com/old"]), encoding="utf-8")
    mem = TopicMemory(tmp_path / "mem.json")

    candidates = [
        {
            "title": "Слухи об акциях и скандал на рынке",
            "url": "https://example.com/fluff",
            "source": "rss:TechCrunch AI",
            "summary": "Рыночные слухи без практики.",
            "score": 5.0,
        },
        {
            "title": "Open-source MCP агент для автоматизации API и Python-пайплайнов",
            "url": "https://github.com/example/mcp-agent",
            "source": "github",
            "summary": "Практический CLI и SDK инструмент для автоматизации рабочих задач.",
            "facts": ["Инструмент MCP Agent поддерживает Python SDK и JSON-валидацию."],
            "score": 88.0,
        },
        {
            "title": "Старая новость",
            "url": "https://example.com/old",
            "source": "rss:Habr AI",
            "score": 99.0,
        },
    ]

    def fake_llm(model: str, sys_p: str, usr_p: str) -> str:
        if "Критик" in sys_p:
            return json.dumps({"approved": True, "issues": []})
        return json.dumps(
            {
                "title": "MCP-агент для автоматизации API на Python",
                "body": (
                    "<b>MCP-агент для автоматизации API на Python</b>\n\n"
                    "Инструмент переводит рутинные запросы в воспроизводимые шаги со строгой JSON-схемой и проверкой ошибок.\n\n"
                    "<b>Рабочий сценарий:</b>\n"
                    "1. Опишите входные параметры и таймауты.\n"
                    "2. Запустите промпт-шаблон:\n"
                    "<code>Роль: Python-инженер. Задача: оберни вызов API в retry-функцию со схемой Pydantic без внешних фреймворков.</code>\n\n"
                    "Такой подход убирает случайные падения в продакшене.\n"
                    "#промпты #автоматизация #нейросети"
                ),
                "tags": ["промпты", "автоматизация", "нейросети"],
                "image_prompt": "Minimalist architectural studio desk with brushed aluminum laptop and notebook, soft daylight, editorial photography",
                "visuals": [{"kind": "tg_card", "title": "MCP-агент на Python", "steps": ["Схема", "Retry", "Тест"]}],
            },
            ensure_ascii=False,
        )

    with ChannelContext(TG_SCRIPTS) as ctx:
        parser_mod = ctx.import_mod("parser")
        brain = ctx.import_mod("brain")

        picked = parser_mod.fetch_latest_unposted_article(
            sources_override=candidates,
            topic_memory=mem,
            history_file=hist_file,
        )
        assert picked is not None
        assert picked["link"] == "https://github.com/example/mcp-agent"

        post = brain.generate_post_from_article(picked, topic_memory=mem, llm_fn=fake_llm)
        caption = post["formatted_text"]
        assert len(caption) <= 1024
        assert not check_telegram_html_budget(caption, max_len=1024)
        assert not check_no_closing_question(caption)
        assert "https://github.com/example/mcp-agent" in caption


def test_telegram_publisher_strict_single_sendphoto(tmp_path, monkeypatch):
    called_urls: list[str] = []

    def fake_post(url, **kwargs):
        called_urls.append(url)
        resp = MagicMock()
        resp.status_code = 200
        resp.text = '{"ok": true}'
        return resp

    with ChannelContext(TG_SCRIPTS) as ctx:
        config = ctx.import_mod("config")
        publisher = ctx.import_mod("publisher")
        monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "test-token")
        monkeypatch.setattr(config, "TELEGRAM_CHAT_ID", "@neuro_tech2026")
        monkeypatch.setattr(config, "TELEGRAM_ADMIN_CHAT_ID", "")
        monkeypatch.setattr(config, "IMAGE_DIR", tmp_path)
        monkeypatch.setattr(publisher.requests, "post", fake_post)

        # Проверка извлечения заголовка fallback-карточки без обрыва слов посередине
        long_html = (
            "<b>Практический разбор интеграции автономных ИИ-агентов в рабочие процессы команды разработки</b>\n\n"
            "Дополнительное описание."
        )
        headline = publisher._extract_card_headline(long_html, max_len=64)
        assert len(headline) <= 64
        assert headline in long_html
        assert not headline.endswith(("интег", "процес", "разраб"))
        assert "в рабочие" not in headline or headline.endswith("рабочие")

        # Даже если image_path=None, publisher рендерит локальную карточку и шлёт ОДИН sendPhoto (не sendMessage!)
        ok = publisher.publish_to_telegram(
            "<b>Практический разбор</b>\n\nГотовый шаблон в канале.",
            image_path=None,
            reply_markup=publisher.build_bot_reply_markup(),
        )
        assert ok is True
        assert called_urls == ["https://api.telegram.org/bottest-token/sendPhoto"]


def test_post_lead_magnet_tuple_fix_and_weekly_report(tmp_path, monkeypatch):
    sent_payloads: list[dict] = []

    def fake_post(url, **kwargs):
        sent_payloads.append({"url": url, "data": kwargs.get("data"), "json": kwargs.get("json")})
        resp = MagicMock()
        resp.status_code = 200
        resp.text = '{"ok": true}'
        return resp

    with ChannelContext(TG_SCRIPTS) as ctx:
        config = ctx.import_mod("config")
        lead_magnet = ctx.import_mod("post_lead_magnet")
        publisher = ctx.import_mod("publisher")
        weekly_report = ctx.import_mod("weekly_report")
        analytics = ctx.import_mod("analytics")

        monkeypatch.setattr(config, "IMAGE_DIR", tmp_path)
        monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "test-token")
        monkeypatch.setattr(config, "TELEGRAM_CHAT_ID", "@neuro_tech2026")
        monkeypatch.setattr(config, "TELEGRAM_ADMIN_CHAT_ID", "414089790")
        monkeypatch.setattr(publisher.requests, "post", fake_post)
        monkeypatch.setattr(weekly_report.requests, "post", fake_post)

        text, markup = lead_magnet.build_lead_magnet_payload()
        assert len(text) <= 1024
        assert not check_telegram_html_budget(text, max_len=1024)
        assert not check_no_closing_question(text)
        assert "dzen.ru/neuro_hacks_ai" in markup["inline_keyboard"][0][0]["url"]
        assert "OtchetDzenBot" not in text
        assert "prompts2026" not in text

        ok = lead_magnet.publish_lead_magnet_post()
        assert ok is True
        photo_calls = [c for c in sent_payloads if c["url"].endswith("/sendPhoto")]
        assert len(photo_calls) == 1

        # Проверка weekly_report без AttributeError (config.os) и без статического спама Telega.in
        mem = TopicMemory(tmp_path / "mem.json")
        mem.record("Тестовая статья", "https://example.com/1", ["промпты"], channel="telegram")
        hist = [
            {"timestamp": 1_800_000_000, "title": "Пост 1", "tags": ["промпты", "агенты"], "views": 420, "forwards": 18}
        ]
        monkeypatch.setattr(analytics, "load_analytics_history", lambda: hist)
        report = weekly_report.build_weekly_report_text(history=hist, topic_memory=mem, now_ts=1_800_000_100)
        assert "Telega.in" not in report
        assert "взаимопиар" not in report
        assert "420" in report
        assert weekly_report.generate_and_send_weekly_report() is True


def test_telegram_brain_overflow_escapes_html_and_respects_1024_budget(tmp_path):
    """Регрессия: при длинном тексте/URL и <v2> & в заголовке подпись экранируется, не дублирует заголовок и <= 1024."""
    title = "Инструмент <v2> & автоматизация пайплайнов 2026"
    long_url = "https://example.com/very-long-article-path/" + ("segment/" * 18) + "end"
    long_body = (
        f"{title}\n\n"
        "<b>Детальный разбор</b> с <code>примером & шагами</code>: "
        + ("практический сценарий внедрения с проверкой схемы и таймаутов " * 22)
    )

    def overflow_llm(model: str, sys_p: str, usr_p: str) -> str:
        if "Критик" in sys_p:
            return json.dumps({"approved": True, "issues": []})
        return json.dumps(
            {
                "title": title,
                "body": long_body,
                "tags": ["промпты", "автоматизация"],
                "image_prompt": "Minimalist studio desk with laptop and notebook, natural daylight, editorial photography",
            },
            ensure_ascii=False,
        )

    with ChannelContext(TG_SCRIPTS) as ctx:
        config = ctx.import_mod("config")
        brain = ctx.import_mod("brain")
        mem = TopicMemory(tmp_path / "mem.json")

        post = brain.generate_post_from_article(
            {
                "title": title,
                "link": long_url,
                "content": "Описание инструмента <v2> & пайплайна.",
            },
            topic_memory=mem,
            llm_fn=overflow_llm,
            use_llm_critic=False,
        )
        caption = post["formatted_text"]
        assert len(caption) <= 1024
        assert not check_telegram_html_budget(caption, max_len=1024)
        assert "&lt;v2&gt; &amp;" in caption
        assert caption.count("&lt;v2&gt; &amp;") == 1
        assert config.MONETIZATION_CTA in caption
        assert long_url in caption

        # Прямая проверка _fit_telegram_caption_safely при переполнении и <v2> & в заголовке
        fitted = brain._fit_telegram_caption_safely(
            title,
            long_body,
            source_url=long_url,
            cta_html=config.MONETIZATION_CTA,
            max_len=1024,
        )
        assert len(fitted) <= 1024
        assert not check_telegram_html_budget(fitted, max_len=1024)
        assert fitted.count("&lt;v2&gt; &amp;") == 1
        assert "<b>Инструмент &lt;v2&gt; &amp; автоматизация пайплайнов 2026</b>" in fitted
        assert config.MONETIZATION_CTA in fitted
