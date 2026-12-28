from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

from PIL import Image

from neuro_core.topic_memory import TopicMemory
from neuro_core.validator import check_no_closing_question
from tests_channels.conftest import ChannelContext, DZEN_SCRIPTS


def test_dzen_config_and_brain_with_mock_llm(tmp_path):
    body_paragraphs = [
        "## Введение в локальную автоматизацию",
        "В 2026 году локальные пайплайны автоматизации позволяют экономить до нескольких часов в неделю за счёт воспроизводимых шагов и чёткого контроля формата.",
        "[[VISUAL_1]]",
        "## Практический сценарий настройки",
        "Разберём пошаговую архитектуру подключения MCP-серверов, валидации JSON-схемы и повторных попыток при сетевых сбоях в Python-скриптах.",
        "Каждый шаг контура отделяется от генерации текста, что снижает долю галлюцинаций и упрощает тестирование на реальных документах.",
        "[PROMPT]Роль: инженер автоматизации.\nЗадача: составь чек-лист проверки API-пайплайна с 3 уровнями фоллбэка и форматом отчёта JSON.[/PROMPT]",
        "[[VISUAL_2]]",
        "## Итоги внедрения",
        "Такая архитектура работает стабильно в CI и даёт предсказуемое качество без ручной правки.",
        "Подробная библиотека шаблонов доступна в Telegram-канале @neuro_tech2026: https://t.me/neuro_tech2026.",
    ]
    # Добиваем длину в диапазон 3000..5500 символов чистым практическим текстом
    filler = " Настройка логирования, разделение ролей скаута и критика, а также хранение истории тем в JSON исключают повторы и повышают дочитывания."
    while len("\n\n".join(body_paragraphs)) < 3200:
        body_paragraphs.insert(4, filler.strip() * 3)
    body_text = "\n\n".join(body_paragraphs)

    payload = json.dumps(
        {
            "title": "Практический контур автоматизации ИИ-задач в 2026 году",
            "body": body_text,
            "tags": ["нейросети", "автоматизация", "промпты"],
            "image_prompt": "Warm editorial magazine illustration in textured paper risograph style, brass compass sorting index cards, cream and terracotta palette, zero text",
            "visuals": [
                {
                    "kind": "dzen_cover",
                    "title": "Практический контур автоматизации",
                    "subtitle": "Пошаговый разбор",
                },
                {
                    "kind": "dzen_diagram",
                    "title": "Схема пайплайна",
                    "steps": ["Скаут", "Редактор", "Валидатор"],
                },
            ],
        },
        ensure_ascii=False,
    )

    def fake_llm(model: str, sys_p: str, usr_p: str) -> str:
        if "Критик" in sys_p or "шеф-редактор" in sys_p:
            return json.dumps({"approved": True, "issues": []})
        return payload

    with ChannelContext(DZEN_SCRIPTS) as ctx:
        config = ctx.import_mod("config")
        agent_brain = ctx.import_mod("agent_brain")

        assert "[НейроСети 2026](https://" not in config.SYSTEM_INSTRUCTION
        assert config.USER_DATA_DIR == Path.home() / ".dzen_profile"

        memory = TopicMemory(tmp_path / "mem.json")
        article = agent_brain.generate_article(
            analytics_data={"recommendations": ["Усилить блок с промптами"]},
            topic_memory=memory,
            llm_fn=fake_llm,
            sources_override=[
                {
                    "title": "MCP Server Automation Toolkit",
                    "url": "https://github.com/example/mcp-toolkit",
                    "source": "github",
                    "summary": "Toolkit for reliable Python + MCP workflows.",
                    "facts": ["Toolkit for reliable Python + MCP workflows."],
                    "keywords": ["mcp", "python", "automation"],
                }
            ],
        )

        assert 3000 <= len(article["content"]) <= 5500
        assert "## " in article["content"]
        assert "[PROMPT]" in article["content"]
        assert "[[VISUAL_1]]" in article["content"]
        assert "](" not in article["content"]
        assert not check_no_closing_question(article["content"])
        assert len(article["visuals"]) >= 2


def test_dzen_image_generator_compat_and_multi_visuals(tmp_path, monkeypatch):
    with ChannelContext(DZEN_SCRIPTS) as ctx:
        config = ctx.import_mod("config")
        img_gen = ctx.import_mod("image_generator")
        monkeypatch.setattr(config, "IMAGE_DIR", tmp_path)

        cover_compat = img_gen.generate_and_download_image(
            "Minimalist desk with laptop and paper notebook",
            filename_prefix="compat_cover",
            use_remote_apis=False,
        )
        assert cover_compat.is_file()
        with Image.open(cover_compat) as im:
            assert im.size == (1280, 720)

        cover, inline = img_gen.generate_article_visuals(
            {
                "title": "Архитектура ИИ-конвейера",
                "image_prompt": "Modern sunlit desk with laptop",
                "visuals": [
                    {"kind": "dzen_cover", "title": "Архитектура ИИ-конвейера"},
                    {"kind": "dzen_diagram", "title": "Этапы обработки", "steps": ["Сбор", "Проверка", "Вывод"]},
                    {"kind": "dzen_comparison", "title": "Сравнение", "comparison_rows": [["A", "B", "C"]]},
                ],
            },
            output_dir=tmp_path,
            use_remote_apis=False,
        )
        assert cover.is_file()
        assert len(inline) == 2
        assert all(p.is_file() for p in inline)


def test_dzen_publisher_strips_markers_and_uploads_inline_visuals(tmp_path, monkeypatch):
    cover_file = tmp_path / "cover.png"
    inline_file = tmp_path / "inline1.png"
    Image.new("RGB", (640, 360), (20, 30, 40)).save(cover_file)
    Image.new("RGB", (640, 360), (240, 240, 240)).save(inline_file)

    typed_tokens: list[str] = []
    uploaded_files: list[str] = []

    with ChannelContext(DZEN_SCRIPTS) as ctx:
        config = ctx.import_mod("config")
        publisher = ctx.import_mod("publisher")
        monkeypatch.setattr(config, "BASE_DIR", tmp_path)
        monkeypatch.setattr(config, "USER_DATA_DIR", tmp_path / "profile")
        (tmp_path / "profile").mkdir()

        raw_content = (
            "## Первый шаг настройки\n\n"
            "Описание работы с [GitHub](https://github.com/MaxiSmail).\n\n"
            "[[VISUAL_1]]\n\n"
            "[PROMPT]Собери отчёт по логам.[/PROMPT]\n\n"
            "СТАРЫЙ ЗАГОЛОВОК КАПСОМ\n\n"
            "Финальный вывод без вопросов."
        )
        blocks = publisher.prepare_dzen_render_blocks(raw_content)
        types = [b["type"] for b in blocks]
        assert types == ["heading", "paragraph", "visual", "prompt", "heading", "paragraph"]
        all_texts = " ".join(b.get("text", "") for b in blocks)
        assert "## " not in all_texts
        assert "[PROMPT]" not in all_texts
        assert "[[VISUAL_1]]" not in all_texts
        assert "](" not in all_texts

        # Mock Playwright session & file chooser
        fake_page = MagicMock()
        fake_page.url = "https://dzen.ru/profile/editor/neuro_hacks_ai"
        fake_page.keyboard.type.side_effect = lambda tok, **kw: typed_tokens.append(tok)

        fake_loc = MagicMock()
        fake_loc.first = fake_loc
        fake_loc.last = fake_loc
        fake_loc.nth.return_value = fake_loc
        fake_loc.count.return_value = 1
        fake_loc.is_visible.return_value = True
        fake_page.locator.return_value = fake_loc

        class _FakeFCManager:
            def __init__(self):
                self.value = MagicMock()
                self.value.set_files.side_effect = lambda p: uploaded_files.append(Path(p).name)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        fake_page.expect_file_chooser.side_effect = lambda **kw: _FakeFCManager()

        fake_context = MagicMock()
        fake_context.pages = [fake_page]
        fake_pw = MagicMock()
        fake_pw.chromium.launch_persistent_context.return_value = fake_context

        class _FakeSyncPW:
            def __enter__(self):
                return fake_pw

            def __exit__(self, *a):
                return False

        monkeypatch.setattr(publisher, "sync_playwright", lambda: _FakeSyncPW())
        monkeypatch.setattr(publisher.time, "sleep", lambda s: None)

        ok = publisher.publish_to_dzen(
            {"title": "Тест публикации", "content": raw_content, "tags": ["нейросети"]},
            image_path=cover_file,
            inline_images=[inline_file],
        )
        assert ok is True
        assert uploaded_files == ["cover.png", "inline1.png"]
        joined = "".join(typed_tokens)
        assert "## " not in joined
        assert "[[VISUAL_1]]" not in joined
        assert "[PROMPT]" not in joined


def test_dzen_analytics_dynamic_metrics_and_no_static_boilerplate(tmp_path):
    arch = tmp_path / "archive"
    arch.mkdir()
    for i in range(2):
        (arch / f"post_{i}.json").write_text(
            json.dumps({"article": {"title": f"Post {i}", "tags": ["промпты", "ии"]}}),
            encoding="utf-8",
        )

    stats = (
        "Статистика канала\n3 — все подписчики\n"
        "Принесли больше всего подписчиков\n"
        "Как автоматизировать отчёты в 2026 году\n"
        "Самые вовлекающие публикации\n"
        "Разбор локальных моделей\n"
    )
    money = "Монетизация\nЕщё 18 часов до подключения монетизации\n30 ч"
    history = [{"subscribers_count": 1, "watch_hours_30d": 6.0}]

    with ChannelContext(DZEN_SCRIPTS) as ctx:
        analytics = ctx.import_mod("analytics")
        res = analytics.analyze_dzen_metrics(stats, money, history=history, archive_dir=arch)

        assert res["subscribers_count"] == 3
        assert res["subscribers_delta"] == 2
        assert res["watch_hours_30d"] == 12.0
        assert res["remaining_hours_to_monetization"] == 18.0
        assert res["published_count"] == 2
        joined_recs = " ".join(res["recommendations"])
        assert "Канал имеет низкие охваты" not in joined_recs
        assert "12.0 ч" in joined_recs
        assert "+2" in joined_recs


def test_dzen_publisher_inline_visual_marker_inside_paragraph():
    """Регрессия: маркер [[VISUAL_2]] внутри абзаца должен расщеплять блок и порождать visual-элемент."""
    with ChannelContext(DZEN_SCRIPTS) as ctx:
        publisher = ctx.import_mod("publisher")
        raw = "Текст с инлайн [[VISUAL_2]] маркером внутри абзаца."
        blocks = publisher.prepare_dzen_render_blocks(raw)
        assert blocks == [
            {"type": "paragraph", "text": "Текст с инлайн"},
            {"type": "visual", "index": 2},
            {"type": "paragraph", "text": "маркером внутри абзаца."},
        ]
        for blk in blocks:
            if blk["type"] != "visual":
                assert "  " not in blk["text"]
                assert "[[VISUAL_" not in blk["text"]


def test_dzen_imports_work_without_pythonpath():
    """Регрессия: импорты Dzen (config, agent_brain, main) должны находить neuro_core без PYTHONPATH."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    proc = subprocess.run(
        [sys.executable, "-c", "import config, agent_brain, main"],
        cwd=str(DZEN_SCRIPTS),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.returncode == 0
