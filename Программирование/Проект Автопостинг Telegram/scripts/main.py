import argparse
import json
import sys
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
from neuro_core.editorial import EditorialError  # noqa: E402
from neuro_core.pdf_guide_builder import build_pdf_from_markdown_pack  # noqa: E402
from neuro_core.sync_issue import load_latest_issue, mark_issue_published  # noqa: E402
from neuro_core.topic_memory import TopicMemory  # noqa: E402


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


def run_goodies_drop(*, pack_override: Path | None = None) -> bool:
    """
    Верстает журнальную PDF-шпаргалку с готовыми промптами (НЕ сырой .md!)
    и публикует её прямо в Telegram-канал с живой подводкой.
    """
    print("=" * 60)
    print(f"ПУБЛИКАЦИЯ ЖУРНАЛЬНОЙ PDF-ШПАРГАЛКИ В TELEGRAM ({config.TELEGRAM_CHAT_ID})")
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

    from neuro_core.art_director import ArtDirector

    banner_tmp = config.IMAGE_DIR / f"pdf_banner_{chosen.stem}.png"
    banner_path = None
    try:
        director = ArtDirector()
        banner_path, _ = director.generate_raw_scene(
            f"Vivid sunlit studio photography for a practical AI guide: {chosen.stem.replace('-', ' ')}, warm golden light, crisp depth of field, clean aesthetic, zero text",
            banner_tmp,
            target_size=(1120, 640),
        )
    except Exception:
        banner_path = None

    pdf_out = config.PDF_OUTPUT_DIR / f"{chosen.stem}.pdf"
    pdf_path, title, sections = build_pdf_from_markdown_pack(chosen, pdf_out, banner_image_path=banner_path)
    if banner_tmp.exists():
        try:
            banner_tmp.unlink()
        except Exception:
            pass

    bullets_html = (
        "\n".join(f"• {sec}" for sec in sections[:4])
        if sections
        else "• Проверенные рабочие шаблоны, которые можно копировать и подставлять под свои задачи"
    )
    caption = (
        f"📄 <b>Гайд недели: {title}</b>\n\n"
        f"Собрал в один аккуратный PDF — <i>удобно открыть прямо с телефона и копировать готовые формулировки</i>. Внутри:\n"
        f"{bullets_html}\n\n"
        f"{config.MONETIZATION_CTA}\n"
        f"#гайд #промпты #нейросети"
    )
    reply_markup = publisher.build_bot_reply_markup("📖 Больше разборов в Дзене", url=config.DZEN_URL)
    ok = publisher.publish_document_to_telegram(pdf_path, caption, reply_markup=reply_markup)
    if ok and not pack_override:
        sent = _load_goodies_history()
        if chosen.name not in sent:
            sent.append(chosen.name)
            _save_goodies_history(sent)
        analytics.record_post_event(f"PDF-гайд: {title}", ["гайд", "промпты"], config.TELEGRAM_URL)
    return ok


def _publish_generated_post(post_data: dict, *, source_link: str, memory: TopicMemory, is_sync: bool = False) -> bool:
    post_format = post_data.get("post_format") or "photo"
    dzen_url = post_data.get("dzen_article_url") or config.DZEN_URL
    btn_label = "📖 Читать полный разбор в Дзене" if post_data.get("dzen_article_url") else "📖 Разборы в Дзене"
    reply_markup = publisher.build_bot_reply_markup(btn_label, url=dzen_url)

    image_path = None
    if post_format == "text":
        print("\n[3/4] Формат выпуска: развёрнутый текстовый разбор/шпаргалка (без навязанной карточки).")
        success = publisher.publish_text_to_telegram(
            post_data["formatted_text"],
            reply_markup=reply_markup,
        )
    else:
        try:
            image_path, _backend = image_gen.generate_image(
                post_data["image_prompt"],
                title=post_data.get("title", ""),
                visuals=post_data.get("visuals"),
            )
        except Exception as e:
            print(f"🛑 Стоп-кран визуала Telegram: {e}")
            publisher.send_admin_notification(
                f"Не удалось сгенерировать качественную иллюстрацию для поста «{post_data.get('title')}»: {e}",
                success=False,
            )
            return False

        print("\n[3/4] Журнальная иллюстрация готова и прошла Vision-проверку.")
        success = publisher.publish_to_telegram(
            post_data["formatted_text"],
            image_path,
            reply_markup=reply_markup,
        )

    if success:
        if source_link:
            history = parser.load_history()
            if source_link not in history:
                history.append(source_link)
                parser.save_history(history)

        memory.record(
            title=post_data.get("title") or "",
            url=source_link or dzen_url,
            keywords=post_data.get("keywords") or post_data.get("tags") or [],
            channel="telegram",
            topic_key=post_data.get("topic_key"),
        )
        analytics.record_post_event(post_data.get("title", ""), post_data.get("tags", []), dzen_url)

        if is_sync:
            mark_issue_published("telegram", path=config.LATEST_ISSUE_FILE)

        if image_path and Path(image_path).exists():
            try:
                Path(image_path).unlink()
            except Exception:
                pass
        print("\n[4/4] Пост успешно опубликован в Telegram!")
    return success


def run_autopilot(*, force_format: str | None = None, sync_only: bool = False) -> bool:
    print("=" * 60)
    print(f"ЗАПУСК TELEGRAM-АВТОПИЛОТА {config.BRAND_NAME} ({config.TELEGRAM_CHAT_ID})")
    print("=" * 60)

    memory = TopicMemory(config.TOPIC_MEMORY_FILE)
    memory.ingest_legacy_posted_history(config.HISTORY_FILE, channel="telegram")

    # 1. Приоритет: синхронный выпуск из Дзена (единая тема + точная ссылка на статью)
    latest_issue = load_latest_issue(config.LATEST_ISSUE_FILE)
    if latest_issue and not latest_issue.telegram_published:
        print(f"\n[1/4] Синхронизация со свежим выпуском Дзена: '{latest_issue.title}' ({latest_issue.dzen_url})")
        try:
            post_data = brain.generate_post_from_sync_issue(
                latest_issue,
                post_format=force_format,
                topic_memory=memory,
                strict_stop_gate=True,
            )
        except EditorialError as exc:
            print(f"🛑 СТОП-КРАН КАЧЕСТВА Telegram (sync): {exc}")
            publisher.send_admin_notification(
                f"Стоп-кран качества отменил синхронный пост Telegram по теме «{latest_issue.title}»:\n{exc}",
                success=False,
            )
            return False
        return _publish_generated_post(
            post_data,
            source_link=latest_issue.source_url or latest_issue.dzen_url,
            memory=memory,
            is_sync=True,
        )

    if sync_only:
        print("Нового неопубликованного синхронного выпуска Дзена нет (режим sync_only).")
        return True

    # 2. Самостоятельная живая заметка/шпаргалка в межвыпускной день (через Scout + рубрикатор)
    article = parser.fetch_latest_unposted_article(
        topic_memory=memory,
        enable_gemini_grounding=bool(config.GEMINI_API_KEY),
    )
    if not article:
        print("Свежих достойных материалов не найдено.")
        return False

    print(f"\n[1/4] Самостоятельный пост по теме: {article['title']}")
    try:
        post_data = brain.generate_post_from_article(
            article,
            post_format=force_format,
            topic_memory=memory,
            strict_stop_gate=True,
        )
    except EditorialError as exc:
        print(f"🛑 СТОП-КРАН КАЧЕСТВА Telegram: {exc}")
        publisher.send_admin_notification(
            f"Стоп-кран качества отменил пост Telegram по теме «{article['title']}»:\n{exc}",
            success=False,
        )
        return False

    return _publish_generated_post(
        post_data,
        source_link=article.get("link") or "",
        memory=memory,
        is_sync=False,
    )


def main(argv: list[str] | None = None) -> None:
    arg_parser = argparse.ArgumentParser(description=f"Telegram Autoposter ({config.BRAND_NAME})")
    arg_parser.add_argument(
        "--mode",
        choices=("post", "sync", "goodies", "text", "photo", "auto"),
        default="post",
        help="Режим: post/auto (sync с Дзеном или заметка), sync (только по выпуску Дзена), goodies (PDF-шпаргалка), text/photo",
    )
    args = arg_parser.parse_args(argv)
    if args.mode == "goodies":
        ok = run_goodies_drop()
    elif args.mode == "sync":
        ok = run_autopilot(sync_only=True)
    elif args.mode in ("text", "photo"):
        ok = run_autopilot(force_format=args.mode)
    else:
        ok = run_autopilot()

    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
