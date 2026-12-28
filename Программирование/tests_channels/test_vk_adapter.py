from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

from PIL import Image

from neuro_core.topic_memory import TopicMemory
from neuro_core.validator import check_no_closing_question, check_vk_formatting
from tests_channels.conftest import ChannelContext, VK_SCRIPTS


def _build_vk_llm(title: str):
    body = (
        f"{title}\n\n"
        "Разбираем практический пайплайн автоматизации задач в 2026 году без воды и сложных фреймворков.\n\n"
        "Пошаговая схема настройки:\n"
        "1. Подготовьте входные данные и жёсткий формат JSON-схемы.\n"
        "2. Подключите валидацию ответа перед сохранением или отправкой.\n"
        "3. Настройте повторные попытки при временных сетевых сбоях.\n\n"
        "Промпт:\n"
        "  Роль: инженер автоматизации.\n"
        "  Задача: преобразуй заметку в структурированный план из 3 шагов с критериями приёмки.\n\n"
        "Такой контур снижает долю ручных правок и стабильно работает в ежедневных процессах.\n\n"
        "🎁 Готовые промпт-паки и шаблоны доступны в Telegram @neuro_tech2026: https://t.me/OtchetDzenBot?start=prompts2026\n\n"
        "#нейросети #автоматизация #промпты"
    )
    # Добиваем длину до >= 1000 символов
    body += (
        "\n\nДополнительный практический ориентир для команды: фиксируйте каждую удачную итерацию в общем каталоге, "
        "разделяйте этапы поиска источников, генерации текста и независимой проверки фактов, чтобы исключить дублирование тем, "
        "потерю контекста и случайные выдумки моделей в рабочих материалах, инструкциях и регулярных отчётах."
    )
    assert len(body) >= 1000

    def fake_llm(model: str, sys_p: str, usr_p: str) -> str:
        if "Критик" in sys_p or "шеф-редактор" in sys_p:
            return json.dumps({"approved": True, "issues": []})
        return json.dumps(
            {
                "title": title,
                "body": body,
                "tags": ["нейросети", "автоматизация", "промпты"],
                "poll_question": "Какой формат шаблонов внедряете в первую очередь?",
                "poll_options": ["Автоматизация отчётов", "Код-ревью и тесты", "Контент-пайплайны", "Пока изучаю"],
                "image_prompt": "Warm editorial magazine illustration in textured paper risograph style, brass compass sorting index cards on warm cream surface, terracotta and slate blue accents, zero text",
                "visuals": [
                    {"kind": "vk_carousel", "title": title, "bullets": ["Шаг 1", "Шаг 2"], "slide_index": 1, "slide_total": 2},
                    {"kind": "vk_carousel", "title": "Готовый промпт", "steps": ["Роль", "Формат", "Контроль"], "slide_index": 2, "slide_total": 2},
                ],
            },
            ensure_ascii=False,
        )

    return fake_llm


def test_vk_brain_and_carousel_generation(tmp_path):
    with ChannelContext(VK_SCRIPTS) as ctx:
        brain = ctx.import_mod("brain")
        img_gen = ctx.import_mod("image_gen")
        mem = TopicMemory(tmp_path / "mem.json")

        post = brain.generate_post_from_rss(
            {
                "title": "Локальная автоматизация ИИ-процессов",
                "link": "https://example.com/local-ai",
                "content": "Практический разбор интеграции Python и LLM.",
            },
            vk_format="carousel",
            topic_memory=mem,
            llm_fn=_build_vk_llm("Локальная автоматизация ИИ-процессов"),
        )
        text = post["formatted_text"]
        assert not check_vk_formatting(text)
        assert not check_no_closing_question(text)
        assert ">>>" not in text
        assert "<b>" not in text

        slides = img_gen.generate_carousel_images(post, output_dir=tmp_path, use_remote_apis=False)
        assert 2 <= len(slides) <= 4
        for s in slides:
            with Image.open(s) as im:
                assert im.size == (1080, 1080)


def test_vk_publisher_error_27_alerts_and_user_token_carousel(tmp_path, monkeypatch):
    slide1 = tmp_path / "slide1.png"
    slide2 = tmp_path / "slide2.png"
    Image.new("RGB", (600, 600), (15, 17, 21)).save(slide1)
    Image.new("RGB", (600, 600), (240, 240, 240)).save(slide2)

    with ChannelContext(VK_SCRIPTS) as ctx:
        config = ctx.import_mod("config")
        publisher = ctx.import_mod("publisher")

        monkeypatch.setattr(config, "VK_ACCESS_TOKEN", "group-token")
        monkeypatch.setattr(config, "VK_GROUP_ID", "237303605")
        monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "tg-bot-tok")
        monkeypatch.setattr(config, "TELEGRAM_ADMIN_CHAT_ID", "414089790")

        # 1. Тест диагностики Error 27 (когда VK_USER_TOKEN отсутствует) + алерт в Telegram
        monkeypatch.setattr(config, "VK_USER_TOKEN", None)
        tg_alerts: list[dict] = []

        def fake_get_err27(url, **kwargs):
            r = MagicMock()
            r.raise_for_status = lambda: None
            r.json.return_value = {"error": {"error_code": 27, "error_msg": "Group authorization failed"}}
            return r

        def fake_post_err27(url, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.raise_for_status = lambda: None
            if "api.telegram.org" in url:
                tg_alerts.append(kwargs.get("json"))
                r.json.return_value = {"ok": True}
            elif "wall.post" in url:
                r.json.return_value = {"response": {"post_id": 101}}
            else:
                r.json.return_value = {"response": {"owner_id": -237303605, "id": 5}}
            return r

        monkeypatch.setattr(publisher.requests, "get", fake_get_err27)
        monkeypatch.setattr(publisher.requests, "post", fake_post_err27)

        ok = publisher.publish_to_vk("Чистый пост без HTML", image_paths=[slide1, slide2])
        assert ok is True
        assert any("Error 27" in a["text"] for a in tg_alerts)

        # 2. Тест успешной загрузки карусели с VK_USER_TOKEN
        monkeypatch.setattr(config, "VK_USER_TOKEN", "user-token-ok")
        upload_tokens_seen: list[str] = []
        posted_attachments: list[str] = []
        photo_counter = {"n": 0}

        def fake_get_ok(url, **kwargs):
            upload_tokens_seen.append(kwargs["params"]["access_token"])
            r = MagicMock()
            r.raise_for_status = lambda: None
            r.json.return_value = {"response": {"upload_url": "https://pu.vk.com/upload"}}
            return r

        def fake_post_ok(url, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.raise_for_status = lambda: None
            if "pu.vk.com" in url:
                r.json.return_value = {"server": 1, "photo": "raw", "hash": "h"}
            elif "photos.saveWallPhoto" in url:
                photo_counter["n"] += 1
                r.json.return_value = {"response": [{"owner_id": -237303605, "id": 700 + photo_counter["n"]}]}
            elif "polls.create" in url:
                r.json.return_value = {"response": {"owner_id": -237303605, "id": 88}}
            elif "wall.post" in url:
                posted_attachments.append(kwargs["data"].get("attachments", ""))
                r.json.return_value = {"response": {"post_id": 202}}
            return r

        monkeypatch.setattr(publisher.requests, "get", fake_get_ok)
        monkeypatch.setattr(publisher.requests, "post", fake_post_ok)

        ok2 = publisher.publish_to_vk(
            "Пост с каруселью",
            image_paths=[slide1, slide2],
            poll_question="Вопрос опроса",
            poll_options=["Вариант 1", "Вариант 2"],
        )
        assert ok2 is True
        assert upload_tokens_seen == ["user-token-ok", "user-token-ok"]
        assert posted_attachments == ["photo-237303605_701,photo-237303605_702,poll-237303605_88"]


def test_vk_main_history_migration_dzen_handoff_and_video(tmp_path, monkeypatch):
    hist_file = tmp_path / "posted_history.json"
    hist_file.write_text(json.dumps(["https://habr.com/ru/articles/1105220/"]), encoding="utf-8")

    dzen_arch = tmp_path / "dzen_archive"
    dzen_arch.mkdir()
    (dzen_arch / "post_20261213_100000.json").write_text(
        json.dumps(
            {
                "timestamp": "20261213_100000",
                "article": {
                    "title": "Свежая статья Дзена для адаптации в VK",
                    "content": "## Разбор инструмента\nПрактический текст для специалистов.\n[PROMPT]Сделай план[/PROMPT]",
                    "tags": ["нейросети", "дзен"],
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    with ChannelContext(VK_SCRIPTS) as ctx:
        vk_main = ctx.import_mod("main")
        vk_pub = ctx.import_mod("publisher")
        mem = TopicMemory(tmp_path / "mem.json")

        published_calls: list[dict] = []
        monkeypatch.setattr(
            vk_pub,
            "publish_to_vk",
            lambda text, image_path=None, poll_question=None, poll_options=None, **kw: published_calls.append(
                {"text": text, "images": kw.get("image_paths")}
            )
            or True,
        )

        ok = vk_main.run_mode_auto(
            archive_dir=dzen_arch,
            history_file=hist_file,
            topic_memory=mem,
            llm_fn=_build_vk_llm("Свежая статья Дзена для адаптации в VK"),
        )
        assert ok is True
        assert len(published_calls) == 1
        assert len(published_calls[0]["images"]) >= 1

        updated = json.loads(hist_file.read_text(encoding="utf-8"))
        assert len(updated) == 2
        assert updated[0]["url"] == "https://habr.com/ru/articles/1105220/"
        assert updated[1]["key"] == "dzen_archive:post_20261213_100000"

        # Проверка генерации журнальной PDF-шпаргалки вместо сырого .md и видео 9:16
        from neuro_core.pdf_guide_builder import build_pdf_from_guide_dict

        pdf_out = build_pdf_from_guide_dict(
            {
                "title": "Шпаргалка недели",
                "intro": "Короткий практический гайд.",
                "sections": [{"heading": "Разбор переписки", "when": "После созвона", "prompt": "Собери список задач."}],
            },
            tmp_path / "guide.pdf",
        )
        assert pdf_out.is_file()
        assert pdf_out.stat().st_size > 10_000


def test_vk_adapt_dzen_with_dzen_in_topic_memory_does_not_degrade_critic(tmp_path):
    """Регрессия: наличие статьи в TopicMemory (channel='dzen') не должно ронять Критик при адаптации в VK."""
    title = "Гайд по MCP в 2026 году"
    mem = TopicMemory(tmp_path / "mem.json")
    mem.record(title=title, url="", keywords=["mcp", "нейросети"], channel="dzen")

    base_llm = _build_vk_llm(title)
    critic_calls: list[str] = []
    editor_calls: list[str] = []

    def tracking_llm(model: str, sys_p: str, usr_p: str) -> str:
        if "Критик" in sys_p or "шеф-редактор" in sys_p:
            critic_calls.append(usr_p)
        else:
            editor_calls.append(usr_p)
        return base_llm(model, sys_p, usr_p)

    with ChannelContext(VK_SCRIPTS) as ctx:
        brain = ctx.import_mod("brain")
        post = brain.adapt_dzen_article_to_vk(
            title,
            "## Основы MCP\nПрактический текст для специалистов.\n[PROMPT]Сделай конфиг[/PROMPT]",
            keywords=["mcp", "нейросети"],
            topic_memory=mem,
            llm_fn=tracking_llm,
            use_llm_critic=True,
        )
        assert post["title"] == title
        assert len(critic_calls) == 1
        assert len(editor_calls) == 1
        assert 1000 <= len(post["formatted_text"]) <= 1900


def test_vk_upload_single_wall_photo_retries_on_shard_500_and_empty_photo(tmp_path, monkeypatch):
    """Регрессия: при 500 и пустом photo от pu.vk.com делается новый getWallUploadServer и JPEG-фоллбэк."""
    png_file = tmp_path / "slide_1.png"
    Image.new("RGB", (640, 640), (20, 40, 60)).save(png_file)

    with ChannelContext(VK_SCRIPTS) as ctx:
        config = ctx.import_mod("config")
        publisher = ctx.import_mod("publisher")
        monkeypatch.setattr(config, "VK_USER_TOKEN", "user-tok")
        monkeypatch.setattr(publisher.time, "sleep", lambda s: None)

        server_calls: list[str] = []
        upload_attempts: list[dict] = []

        def fake_get(url, **kwargs):
            idx = len(server_calls) + 1
            shard_url = f"https://pu.vk.com/shard_{idx}"
            server_calls.append(shard_url)
            r = MagicMock()
            r.raise_for_status = lambda: None
            r.json.return_value = {"response": {"upload_url": shard_url}}
            return r

        def fake_post(url, **kwargs):
            r = MagicMock()
            if url == "https://pu.vk.com/shard_1":
                upload_attempts.append({"url": url, "filename": kwargs["files"]["photo"][0], "mime": kwargs["files"]["photo"][2]})
                r.status_code = 500
                r.json.return_value = {}
            elif url == "https://pu.vk.com/shard_2":
                upload_attempts.append({"url": url, "filename": kwargs["files"]["photo"][0], "mime": kwargs["files"]["photo"][2]})
                r.status_code = 200
                r.json.return_value = {"server": 11, "photo": "", "hash": "h2"}
            elif url == "https://pu.vk.com/shard_3":
                upload_attempts.append({"url": url, "filename": kwargs["files"]["photo"][0], "mime": kwargs["files"]["photo"][2]})
                r.status_code = 200
                r.json.return_value = {"server": 12, "photo": '[{"photo":"ok"}]', "hash": "h3"}
            elif "photos.saveWallPhoto" in url:
                r.status_code = 200
                r.raise_for_status = lambda: None
                r.json.return_value = {"response": [{"owner_id": -237303605, "id": 999}]}
            return r

        monkeypatch.setattr(publisher.requests, "get", fake_get)
        monkeypatch.setattr(publisher.requests, "post", fake_post)

        attachment = publisher._upload_single_wall_photo(png_file, 237303605, "user-tok")
        assert attachment == "photo-237303605_999"
        assert len(server_calls) == 3
        assert upload_attempts[0]["mime"] == "image/jpeg"
        assert upload_attempts[0]["filename"].endswith(".jpg")
        assert upload_attempts[1]["mime"] == "image/jpeg"
        assert upload_attempts[2]["mime"] == "image/jpeg"
        assert not png_file.with_name(f"{png_file.stem}_vk_retry.jpg").exists()


def test_vk_carousel_enrichment_fills_sparse_llm_slides() -> None:
    """Регрессия: если LLM вернул vk_carousel только с title/text, слайды наполняются тезисами и нумерацией."""
    from neuro_core.editorial import _normalize_visuals
    from neuro_core.models import ChannelType

    body = (
        "Репозиторий loop-engineering описывает системные циклы оркестрации ИИ-агентов для TypeScript.\n"
        "• Практические паттерны проектирования агентных циклов без потери контекста.\n"
        "• Стартовые шаблоны для быстрого подключения автопроверки кода.\n"
        "• Набор CLI-утилит loop-init, loop-audit и loop-cost для контроля прогонов.\n"
        "Готовые промпты: https://t.me/OtchetDzenBot?start=prompts2026"
    )
    raw = [
        {"kind": "vk_carousel", "title": "Что такое loop engineering"},
        {"kind": "vk_carousel", "title": "Состав репозитория", "text": "Основные компоненты"},
        {"kind": "vk_carousel", "title": "Как внедрить цикл", "points": ["Шаг А", "Шаг Б"]},
    ]
    visuals = _normalize_visuals(raw, ChannelType.VK, "Loop Engineering", body, post_format="carousel")
    carousel_only = [v for v in visuals if v.kind.value == "vk_carousel"]
    assert len(carousel_only) == 3
    for idx, v in enumerate(carousel_only, start=1):
        assert v.slide_index == idx
        assert v.slide_total == 3
        assert v.width == 1080 and v.height == 1080
        assert bool(v.bullets or v.steps or v.code_snippet)
    assert carousel_only[2].bullets == ["Шаг А", "Шаг Б"]


def test_vk_upload_single_wall_photo_retries_on_missing_server_or_hash(tmp_path, monkeypatch):
    """Регрессия: при ответе pu.vk.com без server/hash (или не-dict JSON) шард повторяется без KeyError/AttributeError."""
    png_file = tmp_path / "rgba_slide.png"
    Image.new("RGBA", (320, 240), (15, 30, 45, 180)).save(png_file)

    with ChannelContext(VK_SCRIPTS) as ctx:
        config = ctx.import_mod("config")
        publisher = ctx.import_mod("publisher")
        monkeypatch.setattr(config, "VK_USER_TOKEN", "user-tok")
        monkeypatch.setattr(publisher.time, "sleep", lambda s: None)

        server_calls: list[str] = []

        def fake_get(url, **kwargs):
            idx = len(server_calls) + 1
            shard_url = f"https://pu.vk.com/shard_{idx}"
            server_calls.append(shard_url)
            r = MagicMock()
            r.raise_for_status = lambda: None
            r.json.return_value = {"response": {"upload_url": shard_url}}
            return r

        def fake_post(url, **kwargs):
            r = MagicMock()
            r.status_code = 200
            if url == "https://pu.vk.com/shard_1":
                r.json.return_value = {"photo": '[{"photo":"ok"}]'}  # missing server & hash
            elif url == "https://pu.vk.com/shard_2":
                r.json.return_value = {"server": 10, "photo": '[{"photo":"ok"}]'}  # missing hash
            elif url == "https://pu.vk.com/shard_3":
                r.json.return_value = []  # non-dict JSON
            elif url == "https://pu.vk.com/shard_4":
                r.json.return_value = {"server": 12, "photo": '[{"photo":"ok"}]', "hash": "h4"}
            elif "photos.saveWallPhoto" in url:
                r.raise_for_status = lambda: None
                r.json.return_value = {"response": [{"owner_id": -237303605, "id": 1001}]}
            return r

        monkeypatch.setattr(publisher.requests, "get", fake_get)
        monkeypatch.setattr(publisher.requests, "post", fake_post)

        attachment = publisher._upload_single_wall_photo(png_file, 237303605, "user-tok")
        assert attachment == "photo-237303605_1001"
        assert len(server_calls) == 4
        assert not png_file.with_name(f"{png_file.stem}_vk_retry.jpg").exists()


def test_vk_upload_single_wall_photo_retries_on_empty_save_and_bad_server_data(tmp_path, monkeypatch):
    """Регрессия: не-dict server_data, не-dict response и пустой saveWallPhoto {"response": []} повторяются до 4 попыток."""
    png_file = tmp_path / "slide_empty_save.png"
    Image.new("RGB", (320, 240), (30, 50, 70)).save(png_file)

    with ChannelContext(VK_SCRIPTS) as ctx:
        config = ctx.import_mod("config")
        publisher = ctx.import_mod("publisher")
        monkeypatch.setattr(config, "VK_USER_TOKEN", "user-tok")
        monkeypatch.setattr(publisher.time, "sleep", lambda s: None)

        server_attempt = {"n": 0}
        save_attempt = {"n": 0}

        def fake_get(url, **kwargs):
            server_attempt["n"] += 1
            n = server_attempt["n"]
            r = MagicMock()
            r.raise_for_status = lambda: None
            if n == 1:
                r.json.return_value = []  # non-dict server_data
            elif n == 2:
                r.json.return_value = {"response": []}  # non-dict response
            else:
                r.json.return_value = {"response": {"upload_url": f"https://pu.vk.com/shard_{n}"}}
            return r

        def fake_post(url, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.raise_for_status = lambda: None
            if "pu.vk.com" in url:
                r.json.return_value = {"server": 15, "photo": '[{"photo":"ok"}]', "hash": "h_ok"}
            elif "photos.saveWallPhoto" in url:
                save_attempt["n"] += 1
                if save_attempt["n"] == 1:
                    r.json.return_value = {"response": []}  # empty list, no "error"
                else:
                    r.json.return_value = {"response": [{"owner_id": -237303605, "id": 2002}]}
            return r

        monkeypatch.setattr(publisher.requests, "get", fake_get)
        monkeypatch.setattr(publisher.requests, "post", fake_post)

        attachment = publisher._upload_single_wall_photo(png_file, 237303605, "user-tok")
        assert attachment == "photo-237303605_2002"
        assert server_attempt["n"] == 4
        assert save_attempt["n"] == 2
        assert not png_file.with_name(f"{png_file.stem}_vk_retry.jpg").exists()

