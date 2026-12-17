import argparse
import json
import sys
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

import config  # noqa: E402
import analytics  # noqa: E402
import brain  # noqa: E402
import image_gen  # noqa: E402
import parser  # noqa: E402
import publisher  # noqa: E402
from neuro_core.topic_memory import TopicMemory  # noqa: E402
from neuro_core.video_engine import build_default_video_script, render_vertical_video  # noqa: E402


def _load_goodies_history() -> list[str]:
    if not config.GOODIES_HISTORY_FILE.exists():
        return []
    try:
        data = json.loads(config.GOODIES_HISTORY_FILE.read_text(encoding="utf-8"))
        return [str(x) for x in data] if isinstance(data, list) else []
    except Exception:
        return []


def _save_goodies_history(items: list[str]) -> None:
    config.GOODIES_HISTORY_FILE.write_text(
        json.dumps(items, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _describe_pack(pack_path: Path) -> tuple[str, list[str]]:
    """Извлекает заголовок и первые пункты содержания из Markdown-шпаргалки."""
    title = pack_path.stem.replace("-", " ").title()
    headings: list[str] = []
    for line in pack_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("# ") and title == pack_path.stem.replace("-", " ").title():
            title = stripped[2:].strip()
        elif stripped.startswith("## "):
            headings.append(stripped[3:].strip())
    return title, headings[:4]


def run_goodies_drop(*, pack_override: Path | None = None) -> bool:
    """Публикует готовый документ-шпаргалку с промптами прямо в Telegram-канал (@neuro_tech2026)."""
    print("=" * 60)
    print(f"ПУБЛИКАЦИЯ ДОКУМЕНТА-ШПАРГАЛКИ В TELEGRAM-КАНАЛ ({config.TELEGRAM_CHAT_ID})")
    print("=" * 60)

    packs = sorted(config.GOODIES_DIR.glob("*.md")) if config.GOODIES_DIR.is_dir() else []
    if pack_override and Path(pack_override).is_file():
        chosen = Path(pack_override)
    else:
        if not packs:
            print(f"Файлы шпаргалок не найдены в {config.GOODIES_DIR}")
            return False
        sent = _load_goodies_history()
        remaining = [p for p in packs if p.name not in sent]
        if not remaining:
            sent = []
            remaining = packs
        chosen = remaining[0]

    title, sections = _describe_pack(chosen)
    bullets_html = "\n".join(f"• {sec}" for sec in sections) if sections else "• Проверенные системные промпты и шаблоны"
    caption = (
        f"📎 <b>Шпаргалка канала: {title}</b>\n\n"
        f"Забирайте готовый файл прямо здесь — внутри рабочие шаблоны для копирования:\n"
        f"{bullets_html}\n\n"
        f"Сохраняйте документ в Избранное, чтобы не потерять.\n\n"
        f"{config.MONETIZATION_CTA}\n"
        f"#шпаргалка #промпты #нейросети #автоматизация"
    )
    reply_markup = publisher.build_bot_reply_markup()
    ok = publisher.publish_document_to_telegram(chosen, caption, reply_markup=reply_markup)
    if ok and not pack_override:
        sent = _load_goodies_history()
        if chosen.name not in sent:
            sent.append(chosen.name)
            _save_goodies_history(sent)
        analytics.record_post_event(f"Документ: {title}", ["шпаргалка", "промпты"], config.TELEGRAM_URL)
    return ok


def run_video_drop(*, offline_tts: bool = False) -> bool:
    """Генерирует короткое вертикальное видео 9:16 с озвучкой и публикует его прямо в Telegram-канал."""
    print("=" * 60)
    print(f"ПУБЛИКАЦИЯ КОРОТКОГО 9:16 ВИДЕО В TELEGRAM-КАНАЛ ({config.TELEGRAM_CHAT_ID})")
    print("=" * 60)

    memory = TopicMemory(config.TOPIC_MEMORY_FILE)
    memory.ingest_legacy_posted_history(config.HISTORY_FILE, channel="telegram")

    article = parser.fetch_latest_unposted_article(
        topic_memory=memory,
        enable_gemini_grounding=bool(config.GEMINI_API_KEY),
    )
    topic_title = article["title"] if article else "Практический пайплайн автоматизации с ИИ в 2026 году"
    source_url = article["link"] if article else config.DZEN_URL
    summary = (article.get("summary") or "") if article else ""

    points = [
        line.strip("•-* ").strip()[:110]
        for line in summary.splitlines()
        if len(line.strip()) >= 20
    ][:3]
    if len(points) < 3:
        points = [
            "Разбираем реальный инструмент и задачу без воды",
            "Применяем структурированный системный промпт и автопроверку",
            "Встраиваем связку в ежедневный рабочий процесс за 15 минут",
        ]

    script = build_default_video_script(title=topic_title[:90], points=points, channel="telegram")
    ts = time.strftime("%Y%m%d_%H%M%S")
    mp4_path = config.VIDEO_DIR / f"tg_short_{ts}.mp4"
    meta = render_vertical_video(script, mp4_path, offline_tts=offline_tts)

    caption = (
        f"🎬 <b>Видео-разбор: {topic_title[:110]}</b>\n\n"
        f"Короткий пошаговый разбор ({int(round(float(meta.get('duration_sec', 20))))} сек) — "
        f"главное по теме и алгоритм внедрения.\n\n"
        f"{config.MONETIZATION_CTA}\n"
        f"#видео #нейросети #автоматизация #ai2026"
    )
    reply_markup = publisher.build_bot_reply_markup()
    ok = publisher.publish_video_to_telegram(mp4_path, caption, reply_markup=reply_markup)
    if ok:
        if article and article.get("link"):
            history = parser.load_history()
            if article["link"] not in history:
                history.append(article["link"])
                parser.save_history(history)
        memory.record(
            title=topic_title,
            url=source_url,
            keywords=["видео", "нейросети", "автоматизация"],
            channel="telegram",
        )
        analytics.record_post_event(f"Видео: {topic_title}", ["видео", "нейросети"], source_url)
    if mp4_path.exists():
        try:
            mp4_path.unlink()
        except Exception:
            pass
    return ok


def run_autopilot():
    print("=" * 60)
    print(f"ЗАПУСК АВТОНОМНОГО Telegram-ПОСТИНГА (канал: {config.TELEGRAM_CHAT_ID})")
    print("=" * 60)

    memory = TopicMemory(config.TOPIC_MEMORY_FILE)
    memory.ingest_legacy_posted_history(config.HISTORY_FILE, channel="telegram")

    # 1. Сбор лучшего свежего материала через Scout + TopicMemory
    article = parser.fetch_latest_unposted_article(
        topic_memory=memory,
        enable_gemini_grounding=bool(config.GEMINI_API_KEY),
    )
    if not article:
        print("Завершение работы: свежих новостей не найдено.")
        return

    print(f"\n[1/4] Обработка новости: {article['title']}")

    # 2. Мультиагентная генерация текста поста и карточки/промпта
    try:
        post_data = brain.generate_post_from_article(article, topic_memory=memory)
    except Exception as e:
        print(f"Ошибка на этапе ИИ-генерации: {e}")
        return

    print("\n[2/4] Текст поста сгенерирован и проверен.")

    # 3. Генерация визуала (брендированная карточка / 16:9 иллюстрация + Vision Gate)
    try:
        image_path, image_url = image_gen.generate_image(
            post_data["image_prompt"],
            title=post_data.get("title", ""),
            visuals=post_data.get("visuals"),
        )
    except Exception as e:
        print(f"Ошибка генерации картинки: {e}")
        return

    print("\n[3/4] Изображение сгенерировано и прошло Vision-проверку.")

    # 4. Публикация в Telegram строго единым sendPhoto (с inline-кнопкой на Дзен)
    reply_markup = publisher.build_bot_reply_markup()
    success = publisher.publish_to_telegram(
        post_data["formatted_text"],
        image_path,
        image_url=image_url,
        reply_markup=reply_markup,
    )

    if success:
        history = parser.load_history()
        if article["link"] and article["link"] not in history:
            history.append(article["link"])
            parser.save_history(history)

        memory.record(
            title=post_data.get("title") or article["title"],
            url=article["link"],
            keywords=post_data.get("keywords") or post_data.get("tags") or [],
            channel="telegram",
            topic_key=post_data.get("topic_key"),
        )
        analytics.record_post_event(post_data.get("title", ""), post_data.get("tags", []), article["link"])

        if image_path and Path(image_path).exists():
            try:
                Path(image_path).unlink()
            except Exception:
                pass
        print("\n[4/4] Цикл завершен успешно! Новость опубликована единым sendPhoto и учтена в TopicMemory.")
    else:
        print("\nОшибка на этапе публикации.")


def main(argv: list[str] | None = None) -> None:
    arg_parser = argparse.ArgumentParser(description="Telegram Autoposter («НейроСети 2026»)")
    arg_parser.add_argument(
        "--mode",
        choices=("post", "goodies", "video", "auto"),
        default="post",
        help="Режим публикации: post (статья/карточка), goodies (файл-шпаргалка), video (9:16 ролик), auto",
    )
    args = arg_parser.parse_args(argv)
    if args.mode == "goodies":
        ok = run_goodies_drop()
        if not ok:
            sys.exit(1)
    elif args.mode == "video":
        ok = run_video_drop()
        if not ok:
            sys.exit(1)
    else:
        run_autopilot()


if __name__ == "__main__":
    main()
