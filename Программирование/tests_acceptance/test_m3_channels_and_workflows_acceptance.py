"""Black-box acceptance tests for M3 (Dzen, Telegram, VK adapters and GitHub workflows)."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PIL import Image

from neuro_core.topic_memory import TopicMemory
from neuro_core.validator import (
    check_no_closing_question,
    check_telegram_html_budget,
    check_vk_formatting,
)
from neuro_core.video_engine import resolve_ffmpeg_exe

TESTS_DIR = Path(__file__).resolve().parent
PROGRAMMING_DIR = TESTS_DIR.parent
REPO_ROOT = PROGRAMMING_DIR.parent

DZEN_SCRIPTS = REPO_ROOT / ".agents" / "skills" / "dzen_publisher" / "scripts"
TG_SCRIPTS = PROGRAMMING_DIR / "Проект Автопостинг Telegram" / "scripts"
VK_SCRIPTS = PROGRAMMING_DIR / "Проект Автопостинг VK" / "scripts"
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"

_COLLIDING_MODULES = (
    "config",
    "agent_brain",
    "brain",
    "image_generator",
    "image_gen",
    "publisher",
    "analytics",
    "parser",
    "main",
    "weekly_report",
    "post_lead_magnet",
    "video_clips_generator",
    "telegram_notifier",
    "export_session_from_profile",
)


@contextmanager
def _adapter_env(scripts_dir: Path):
    """Isolate sys.path and sys.modules when importing channel adapters with shared filenames."""
    saved_path = list(sys.path)
    saved_mods: dict[str, ModuleType] = {}
    for name in _COLLIDING_MODULES:
        mod = sys.modules.pop(name, None)
        if mod is not None:
            saved_mods[name] = mod

    for d in (str(DZEN_SCRIPTS), str(TG_SCRIPTS), str(VK_SCRIPTS)):
        while d in sys.path:
            sys.path.remove(d)
    if str(PROGRAMMING_DIR) not in sys.path:
        sys.path.insert(0, str(PROGRAMMING_DIR))
    sys.path.insert(0, str(scripts_dir))
    importlib.invalidate_caches()
    try:
        yield
    finally:
        for name in _COLLIDING_MODULES:
            sys.modules.pop(name, None)
        sys.modules.update(saved_mods)
        sys.path[:] = saved_path


# ---------------------------------------------------------------------------
# 1. Dzen Adapter Acceptance
# ---------------------------------------------------------------------------


def test_dzen_image_generator_and_visuals_acceptance(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _adapter_env(DZEN_SCRIPTS):
        config = importlib.import_module("config")
        image_generator = importlib.import_module("image_generator")

        monkeypatch.setattr(config, "IMAGE_DIR", tmp_path)
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        assert hasattr(image_generator, "generate_and_download_image")

        # Clean 1280x720 cover via offline fallback without pollinations/Avoid:
        cover = image_generator.generate_and_download_image(
            "Автоматизация отчётов на Python",
            filename_prefix="dzen_acc",
            use_remote_apis=False,
        )
        assert isinstance(cover, Path)
        assert cover.is_file()
        assert cover.stat().st_size > 10_240
        with Image.open(cover) as img:
            assert img.size == (1280, 720)

        # generate_article_visuals produces 2-3 visuals (cover + 1-2 inline diagrams)
        article_data = {
            "title": "Оркестратор ИИ-агентов в 2026 году",
            "content": "## Архитектура\n\n[[VISUAL_1]]\n\n[[VISUAL_2]]\n\n[PROMPT]Тест[/PROMPT]",
            "image_prompt": "Minimalist studio desk, aluminum laptop, natural daylight",
        }
        cover_path, inline_images = image_generator.generate_article_visuals(
            article_data,
            output_dir=tmp_path / "bundle",
            use_remote_apis=False,
        )
        assert cover_path.is_file() and cover_path.stat().st_size > 10_240
        assert 1 <= len(inline_images) <= 3
        for inline in inline_images:
            assert inline.is_file() and inline.stat().st_size > 10_240


def test_dzen_publisher_render_blocks_and_inline_upload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _adapter_env(DZEN_SCRIPTS):
        publisher = importlib.import_module("publisher")

        raw_content = (
            "## Первый практический шаг\n\n"
            "Подробности в [НейроСети 2026](https://t.me/neuro_tech2026).\n\n"
            "[[VISUAL_1]]\n\n"
            "[PROMPT]\nРоль: инженер.\nЗадача: проверь схему.\n[/PROMPT]\n\n"
            "[[VISUAL_2]]\n\n"
            "Итоговый вывод без вопросов читателю."
        )
        blocks = publisher.prepare_dzen_render_blocks(raw_content)

        types = [b["type"] for b in blocks]
        assert "heading" in types
        assert "prompt" in types
        assert types.count("visual") == 2

        for blk in blocks:
            if blk["type"] != "visual":
                txt = blk["text"]
                assert "## " not in txt
                assert "[PROMPT]" not in txt and "[/PROMPT]" not in txt
                assert "[[VISUAL_" not in txt
                assert "[НейроСети 2026](" not in txt
                assert "https://t.me/neuro_tech2026" in txt or "https://" not in txt

        # Gate 2 regression: inline [[VISUAL_2]] inside a paragraph splits cleanly preserving surrounding prose
        inline_content = "До схемы [[VISUAL_2]] После схемы"
        inline_blocks = publisher.prepare_dzen_render_blocks(inline_content)
        assert inline_blocks == [
            {"type": "paragraph", "text": "До схемы"},
            {"type": "visual", "index": 2},
            {"type": "paragraph", "text": "После схемы"},
        ]

        # Verify _type_article_blocks triggers upload for both inline images & never types raw markers
        img1 = tmp_path / "inline_1.png"
        img2 = tmp_path / "inline_2.png"
        Image.new("RGB", (640, 360), (30, 40, 50)).save(img1)
        Image.new("RGB", (640, 360), (50, 40, 30)).save(img2)

        uploaded_files: list[Path] = []
        typed_chunks: list[str] = []

        monkeypatch.setattr(publisher, "_upload_dzen_image", lambda page, f, label="": uploaded_files.append(Path(f)) or True)
        monkeypatch.setattr(publisher, "type_humanlike", lambda page, text: typed_chunks.append(text))
        monkeypatch.setattr(publisher.time, "sleep", lambda *_: None)

        fake_page = SimpleNamespace(keyboard=SimpleNamespace(press=lambda *_: None))
        publisher._type_article_blocks(fake_page, {"content": raw_content}, inline_images=[img1, img2])

        assert uploaded_files == [img1, img2]
        joined_typed = "\n".join(typed_chunks)
        assert "[[VISUAL_" not in joined_typed
        assert "[PROMPT]" not in joined_typed
        assert "[НейроСети 2026](" not in joined_typed


def test_dzen_analytics_dynamic_recommendations_and_hygiene(tmp_path: Path) -> None:
    with _adapter_env(DZEN_SCRIPTS):
        analytics = importlib.import_module("analytics")

        archive_dir = tmp_path / "archive"
        archive_dir.mkdir()
        for idx in range(2):
            (archive_dir / f"post_2026120{idx}_120000.json").write_text(
                json.dumps({"article": {"title": f"Статья {idx}", "tags": ["промпты", "python"]}}),
                encoding="utf-8",
            )

        res_low = analytics.analyze_dzen_metrics(
            "12 — все подписчики\nПринесли больше всего подписчиков\nГайд по MCP-агентам 12",
            "Наберите 30 часов\nЕщё 24,5 часов",
            history=[{"subscribers_count": 8, "watch_hours_30d": 2.0}],
            archive_dir=archive_dir,
        )
        res_connected = analytics.analyze_dzen_metrics(
            "150 — все подписчики",
            "Монетизация подключена",
            history=[{"subscribers_count": 150, "watch_hours_30d": 30.0}],
            archive_dir=archive_dir,
        )

        assert res_low["subscribers_count"] == 12
        assert res_low["subscribers_delta"] == 4
        assert res_low["watch_hours_30d"] == 5.5
        assert res_connected["watch_hours_30d"] == 30.0
        assert res_low["recommendations"] != res_connected["recommendations"]
        for rec in res_low["recommendations"]:
            assert "Канал имеет низкие охваты" not in rec

    dzen_root = REPO_ROOT / ".agents" / "skills" / "dzen_publisher"
    conflicts = [p for p in dzen_root.rglob("*DESKTOP-HNDCMMI*") if ".chrome_profile" not in p.parts]
    assert conflicts == []

    export_script = (DZEN_SCRIPTS / "export_session_from_profile.py").read_text(encoding="utf-8").lower()
    assert "c:/users/maksi" not in export_script and "c:\\users\\maksi" not in export_script


# ---------------------------------------------------------------------------
# 2. Telegram Adapter Acceptance
# ---------------------------------------------------------------------------


def test_telegram_brain_and_publisher_single_sendphoto(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _adapter_env(TG_SCRIPTS):
        config = importlib.import_module("config")
        brain = importlib.import_module("brain")
        image_gen = importlib.import_module("image_gen")
        publisher = importlib.import_module("publisher")

        monkeypatch.setattr(config, "IMAGE_DIR", tmp_path)
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "bot-token-test")
        monkeypatch.setattr(config, "TELEGRAM_CHAT_ID", "@neuro_tech2026")
        monkeypatch.setattr(config, "TELEGRAM_ADMIN_CHAT_ID", "414089790")

        tg_body = (
            "<b>Новый релиз локального MCP-сервера для Python</b>\n\n"
            "• Поддерживает потоковую проверку JSON-схемы и строгую типизацию ответов.\n"
            "• Автоматически ограничивает таймауты, повторы и политику отката при 429/5xx.\n"
            "• Работает без внешних платных оркестраторов прямо из командной строки.\n\n"
            "<code>Роль: инженер. Проверь входной JSON по схеме и верни список несоответствий.</code>\n\n"
            "Инструмент упрощает перенос ИИ-агентов в стабильный продакшн-контур и экономит токены."
        )

        def fake_llm(model: str, sys_p: str, usr_p: str) -> str:
            if "Критик" in sys_p:
                return json.dumps({"approved": True, "issues": []})
            return json.dumps({"title": "Локальный MCP-сервер", "body": tg_body, "tags": ["mcp", "python"]}, ensure_ascii=False)

        post = brain.generate_post_from_article(
            {"title": "MCP Server v2", "link": "https://github.com/acme/mcp", "content": "MCP server for Python."},
            topic_memory=TopicMemory(tmp_path / "mem.json"),
            llm_fn=fake_llm,
        )
        caption = post["formatted_text"]
        assert len(caption) <= 1024
        assert check_telegram_html_budget(caption, max_len=1024) == []
        assert check_no_closing_question(caption) == []

        # Mock HTTP calls and verify single sendPhoto (even when image_path=None -> renders fallback card)
        requests_log: list[dict] = []

        def fake_post(url: str, **kwargs):
            requests_log.append({"url": url, "kwargs": kwargs})
            return SimpleNamespace(status_code=200, text="ok")

        monkeypatch.setattr(publisher.requests, "post", fake_post)
        ok = publisher.publish_to_telegram(caption, image_path=None)
        assert ok is True

        channel_calls = [c for c in requests_log if "/sendPhoto" in c["url"] or (
            "/sendMessage" in c["url"] and str(c["kwargs"].get("json", {}).get("chat_id")) == "@neuro_tech2026"
        )]
        assert len(channel_calls) == 1
        assert "/sendPhoto" in channel_calls[0]["url"]
        assert len(channel_calls[0]["kwargs"]["data"]["caption"]) <= 1024
        assert "photo" in channel_calls[0]["kwargs"]["files"]

        # Confirm generate_image returns (Path, backend) tuple cleanly
        card_path, backend = image_gen.generate_image("MCP Server v2", prefer_card=True)
        assert isinstance(card_path, Path) and card_path.is_file()
        assert isinstance(backend, str)

        # Gate 2 regression: TG/scripts/brain.py overflow escaping (<v2> &) + <= 1024 budget
        long_tg_body = (
            "<b>Разбор <v2> & тесты</b>\n\n"
            + ("Пайплайн проверяет схему <v2> & возвращает валидный JSON без сбоев. " * 25)
        )

        def overflow_llm(model: str, sys_p: str, usr_p: str) -> str:
            if "Критик" in sys_p:
                return json.dumps({"approved": True, "issues": []})
            return json.dumps({"title": "Релиз <v2> & схема", "body": long_tg_body, "tags": ["mcp"]}, ensure_ascii=False)

        overflow_post = brain.generate_post_from_article(
            {"title": "Релиз <v2> & схема", "link": "https://example.com/v2?a=1&b=2", "content": "Схема <v2>"},
            topic_memory=TopicMemory(tmp_path / "mem_overflow.json"),
            llm_fn=overflow_llm,
        )
        assert len(overflow_post["formatted_text"]) <= 1024
        assert check_telegram_html_budget(overflow_post["formatted_text"], max_len=1024) == []


def test_telegram_post_lead_magnet_and_weekly_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _adapter_env(TG_SCRIPTS):
        config = importlib.import_module("config")
        publisher = importlib.import_module("publisher")
        post_lead_magnet = importlib.import_module("post_lead_magnet")
        weekly_report = importlib.import_module("weekly_report")

        monkeypatch.setattr(config, "IMAGE_DIR", tmp_path)
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "bot-token-test")
        monkeypatch.setattr(config, "TELEGRAM_CHAT_ID", "@neuro_tech2026")
        monkeypatch.setattr(config, "TELEGRAM_ADMIN_CHAT_ID", "414089790")

        lm_text, markup = post_lead_magnet.build_lead_magnet_payload()
        assert len(lm_text) <= 1024
        assert check_telegram_html_budget(lm_text, max_len=1024) == []
        assert check_no_closing_question(lm_text) == []
        assert "inline_keyboard" in markup
        assert "dzen.ru/neuro_hacks_ai" in markup["inline_keyboard"][0][0]["url"]
        assert "OtchetDzenBot" not in lm_text

        sent_calls: list[dict] = []
        monkeypatch.setattr(
            publisher.requests,
            "post",
            lambda url, **kw: sent_calls.append({"url": url, "kw": kw}) or SimpleNamespace(status_code=200, text="ok"),
        )
        assert post_lead_magnet.publish_lead_magnet_post(require_vision_llm=False) is True
        assert any("/sendPhoto" in c["url"] for c in sent_calls)

        # Weekly report: no config.os bug, dynamic insights from history
        mem = TopicMemory(tmp_path / "mem.json")
        mem.record("Тестовая публикация", url="https://example.com/1", keywords=["python"], channel="telegram")
        now_ts = 1_765_600_000
        history_sparse = [{"timestamp": now_ts - 3600, "tags": ["python"]}]
        history_dense = [{"timestamp": now_ts - i * 3600, "tags": ["agents", "n8n"]} for i in range(7)]

        rep_sparse = weekly_report.build_weekly_report_text(history=history_sparse, topic_memory=mem, now_ts=now_ts)
        rep_dense = weekly_report.build_weekly_report_text(history=history_dense, topic_memory=mem, now_ts=now_ts)
        assert rep_sparse != rep_dense
        assert "Telega.in" not in rep_sparse

        monkeypatch.setattr(
            weekly_report.requests,
            "post",
            lambda url, **kw: SimpleNamespace(status_code=200, text="ok"),
        )
        assert weekly_report.generate_and_send_weekly_report() is True


# ---------------------------------------------------------------------------
# 3. VK Adapter Acceptance
# ---------------------------------------------------------------------------


def test_vk_publisher_error_27_and_5_admin_alerts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    with _adapter_env(VK_SCRIPTS):
        config = importlib.import_module("config")
        publisher = importlib.import_module("publisher")

        monkeypatch.setattr(config, "VK_ACCESS_TOKEN", "group_tok")
        monkeypatch.setattr(config, "VK_USER_TOKEN", "")
        monkeypatch.setattr(config, "VK_GROUP_ID", "237303605")
        monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "tg_tok")
        monkeypatch.setattr(config, "TELEGRAM_ADMIN_CHAT_ID", "")
        monkeypatch.setattr(config, "TELEGRAM_CHAT_ID", "414089790")

        img = tmp_path / "slide.png"
        Image.new("RGB", (640, 640), (20, 25, 35)).save(img)

        tg_alerts: list[dict] = []

        def fake_get(url: str, **kwargs):
            # Simulate VK Error 27 on photos.getWallUploadServer with group auth
            return SimpleNamespace(
                raise_for_status=lambda: None,
                json=lambda: {"error": {"error_code": 27, "error_msg": "Group authorization failed"}},
            )

        def fake_post(url: str, **kwargs):
            if "api.telegram.org" in url:
                tg_alerts.append(kwargs.get("json") or {})
                return SimpleNamespace(status_code=200, text="ok")
            if "wall.post" in url:
                return SimpleNamespace(
                    raise_for_status=lambda: None,
                    json=lambda: {"error": {"error_code": 5, "error_msg": "User authorization failed"}},
                )
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {})

        monkeypatch.setattr(publisher.requests, "get", fake_get)
        monkeypatch.setattr(publisher.requests, "post", fake_post)

        ok = publisher.publish_to_vk("Чистый текст поста ВК без нарушений.", image_paths=[img])
        assert ok is False

        out = capsys.readouterr().out
        assert "Error 27" in out
        assert "Error 5" in out
        assert len(tg_alerts) >= 2
        assert any("Error 27" in a.get("text", "") for a in tg_alerts)
        assert any("Error 5" in a.get("text", "") for a in tg_alerts)
        assert all(str(a.get("chat_id")) == "414089790" for a in tg_alerts)


def test_vk_brain_history_migration_archive_handoff_and_video(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _adapter_env(VK_SCRIPTS):
        config = importlib.import_module("config")
        brain = importlib.import_module("brain")
        vk_main = importlib.import_module("main")
        video_gen = importlib.import_module("video_clips_generator")

        vk_body = (
            "Настройка локальной проверки JSON-ответов модели\n\n"
            + ("Используем Pydantic и детерминированный парсер, чтобы не ловить сбои формата при обработке заявок. " * 11)
            + "\n\nПромпт:\n  Роль: инженер данных.\n  Задача: проверь поля заказа по схеме и выведи JSON.\n\n"
            "Готовые шаблоны доступны в боте: https://t.me/OtchetDzenBot?start=prompts2026"
        )

        def fake_llm(model: str, sys_p: str, usr_p: str) -> str:
            if "Критик" in sys_p:
                return json.dumps({"approved": True, "issues": []})
            return json.dumps(
                {
                    "title": "Проверка JSON-ответов модели",
                    "body": vk_body,
                    "tags": ["python", "json"],
                    "poll_question": "Как проверяете вывод LLM?",
                    "poll_options": ["Pydantic", "JSON Schema", "Regex"],
                },
                ensure_ascii=False,
            )

        mem_cross = TopicMemory(tmp_path / "mem.json")
        mem_cross.record(
            title="Проверка JSON-ответов модели",
            url="https://dzen.ru/neuro_hacks_ai",
            keywords=["python", "json"],
            channel="dzen",
        )

        res = brain.adapt_dzen_article_to_vk(
            "Проверка JSON-ответов модели",
            "## Шаг 1\n\n[PROMPT]Тест[/PROMPT]\n\n[[VISUAL_1]]",
            topic_memory=mem_cross,
            llm_fn=fake_llm,
            use_llm_critic=True,
        )
        assert check_vk_formatting(res["formatted_text"]) == []
        assert check_no_closing_question(res["formatted_text"]) == []

        # Backward-compatible posted_history.json migration (str + dict)
        hist_file = tmp_path / "posted_history.json"
        hist_file.write_text(
            json.dumps(
                [
                    "https://example.com/legacy-1?utm_source=vk",
                    {"url": "https://example.com/2", "title": "Второй пост", "mode": "own_rss"},
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        entries, seen_urls, seen_keys = vk_main.migrate_and_extract_seen(vk_main.load_history(hist_file))
        assert len(entries) == 2
        assert "https://example.com/legacy-1" in seen_urls
        assert "https://example.com/2" in seen_urls

        # Dzen archive handoff
        dzen_arch = tmp_path / "dzen_archive"
        dzen_arch.mkdir()
        (dzen_arch / "post_20261213_100000.json").write_text(
            json.dumps(
                {
                    "timestamp": "20261213_100000",
                    "article": {
                        "title": "Свежий гайд Дзена про MCP",
                        "content": "Подробный разбор MCP-инструментов в 2026 году.",
                        "tags": ["mcp"],
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        found = vk_main.find_latest_unadapted_dzen_archive(archive_dir=dzen_arch, history_file=hist_file)
        assert found is not None
        assert found["title"] == "Свежий гайд Дзена про MCP"

        vk_main.record_vk_history(
            key=found["archive_key"],
            title=found["title"],
            mode="dzen_adaptation",
            history_file=hist_file,
            topic_memory=TopicMemory(tmp_path / "mem.json"),
        )
        assert vk_main.find_latest_unadapted_dzen_archive(archive_dir=dzen_arch, history_file=hist_file) is None

        # Real 9:16 MP4 creation from video_clips_generator
        monkeypatch.setattr(config, "GEMINI_API_KEY", "")
        clip_mp4 = tmp_path / "vk_clip_test.mp4"
        clip_info = video_gen.generate_vk_clip_video(
            "Проверка JSON в ИИ-пайплайнах",
            output_mp4=clip_mp4,
            offline_tts=True,
        )
        assert Path(clip_info["mp4_path"]).is_file()
        assert clip_mp4.stat().st_size > 20_000
        ffmpeg = resolve_ffmpeg_exe()
        probe = subprocess.run(
            [str(ffmpeg), "-i", str(clip_mp4)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert "1080x1920" in (probe.stderr or "")
        assert "Audio:" in (probe.stderr or "")


# ---------------------------------------------------------------------------
# 4. GitHub Workflows Acceptance
# ---------------------------------------------------------------------------


def _parse_yaml_with_fallback(raw: str) -> dict | None:
    try:
        import yaml  # type: ignore

        return yaml.safe_load(raw)
    except ImportError:
        return None


def test_github_workflows_compliance_and_cadence() -> None:
    expected = {
        "dzen_publisher.yml": ["0 10 * * 1,3,5,0"],
        "telegram_autopilot.yml": ["0 6 * * *", "0 14 * * 2,5", "0 14 * * 3,0"],
        "vk_publisher.yml": ["0 7 * * *"],
        "telegram_weekly_analytics.yml": ["0 6 * * 1"],
    }

    for fname, expected_crons in expected.items():
        wf_path = WORKFLOWS_DIR / fname
        assert wf_path.is_file(), f"Missing workflow: {wf_path}"
        raw = wf_path.read_text(encoding="utf-8")
        for cron in expected_crons:
            assert cron in raw, f"Expected cron '{cron}' missing in {fname}"

        parsed = _parse_yaml_with_fallback(raw)
        if parsed is not None:
            on_sec = parsed.get("on") or parsed.get(True)
            assert on_sec is not None
            crons = [item.get("cron") for item in (on_sec.get("schedule") or [])]
            assert crons == expected_crons

    vk_raw = (WORKFLOWS_DIR / "vk_publisher.yml").read_text(encoding="utf-8")
    assert "CURRENT_HOUR" not in vk_raw
    assert "VK_USER_TOKEN" in vk_raw
    assert "TELEGRAM_BOT_TOKEN" in vk_raw
    assert "TELEGRAM_CHAT_ID" in vk_raw
    assert "TELEGRAM_ADMIN_CHAT_ID" in vk_raw
    assert "python main.py --mode" in vk_raw
    assert "playwright install --with-deps chromium" in vk_raw
    assert "ffmpeg" in vk_raw

    tg_raw = (WORKFLOWS_DIR / "telegram_autopilot.yml").read_text(encoding="utf-8")
    assert "playwright install --with-deps chromium" in tg_raw
    assert "ffmpeg" in tg_raw
    assert "topic_memory.json" in tg_raw

    dzen_raw = (WORKFLOWS_DIR / "dzen_publisher.yml").read_text(encoding="utf-8")
    assert "playwright install --with-deps chromium" in dzen_raw
    assert "ffmpeg" in dzen_raw
    assert "topic_memory.json" in dzen_raw
    assert "archive/*.json" in dzen_raw


def test_zero_stale_lead_bot_username_across_ecosystem() -> None:
    """Verify zero stale bot username or template bot-username placeholders remain across M1/M2/M3/workflows/tests."""
    stale_bot = "neuro_tech2026" + "_bot"
    stale_placeholder = "[BOT_" + "USERNAME]"
    roots = [
        PROGRAMMING_DIR / "neuro_core",
        PROGRAMMING_DIR / "neuro_tg_bot_worker",
        PROGRAMMING_DIR / "neuro_prompts_catalog",
        PROGRAMMING_DIR / "neuro_growth_assets",
        REPO_ROOT / ".agents" / "skills" / "dzen_publisher",
        PROGRAMMING_DIR / "Проект Автопостинг Telegram",
        PROGRAMMING_DIR / "Проект Автопостинг VK",
        WORKFLOWS_DIR,
        PROGRAMMING_DIR / "tests_channels",
        TESTS_DIR,
    ]
    for root in roots:
        assert root.is_dir(), f"Missing root: {root}"
        for fpath in root.rglob("*"):
            if not fpath.is_file():
                continue
            if any(
                part in {"__pycache__", ".pytest_cache", "node_modules", ".wrangler", ".venv", ".chrome_profile"}
                for part in fpath.parts
            ):
                continue
            if fpath.name == ".env" or fpath.suffix.lower() in {".log", ".png", ".jpg", ".mp4", ".pyc", ".db"}:
                continue
            if fpath.suffix.lower() not in {".py", ".mjs", ".js", ".json", ".md", ".yml", ".yaml", ".toml", ".txt", ".example"}:
                continue
            text = fpath.read_text(encoding="utf-8", errors="replace")
            assert stale_bot not in text, f"Stale bot username found in {fpath}"
            assert stale_placeholder not in text, f"Stale placeholder found in {fpath}"

