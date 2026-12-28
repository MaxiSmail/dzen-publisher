import json
import random
import sys
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

import config  # noqa: E402
import agent_brain  # noqa: E402
import analytics  # noqa: E402
import image_generator  # noqa: E402
import publisher  # noqa: E402
import telegram_notifier  # noqa: E402
from neuro_core.editorial import EditorialError  # noqa: E402
from neuro_core.sync_issue import create_sync_issue_from_dzen  # noqa: E402
from neuro_core.topic_memory import TopicMemory  # noqa: E402


def main():
    print("=" * 60)
    print(f"ЗАПУСК ДЗЕН-АГЕНТА: {config.BRAND_NAME} (СИНХРОННЫЙ ВЫПУСК)")
    print("=" * 60)

    if "--random-delay" in sys.argv:
        delay_minutes = random.randint(2, 25)
        print(f"Выдерживаем естественную паузу {delay_minutes} мин. перед публикацией...")
        time.sleep(delay_minutes * 60)

    if not config.GEMINI_API_KEY and not (config.CF_ACCOUNT_ID and config.CF_API_TOKEN):
        print("Ошибка: не заданы ключи GEMINI_API_KEY / Cloudflare Workers AI!")
        sys.exit(1)

    memory = TopicMemory(config.TOPIC_MEMORY_FILE)
    memory.ingest_dzen_archive(config.ARCHIVE_DIR)

    # 1. Сбор аналитики
    print("\n--- ЭТАП 1: СБОР И АНАЛИЗ СТАТИСТИКИ КАНАЛА ---")
    analytics_data = {}
    try:
        analytics_data = analytics.collect_analytics()
    except Exception as e:
        print(f"Не удалось собрать аналитику (продолжаем без неё): {e}")

    # 2. Генерация статьи с жёстким стоп-краном качества
    print("\n--- ЭТАП 2: АВТОРСКАЯ ГЕНЕРАЦИЯ СТАТЬИ + СТОП-КРАН КАЧЕСТВА ---")
    try:
        article_data = agent_brain.generate_article(
            analytics_data=analytics_data,
            topic_memory=memory,
            strict_stop_gate=True,
        )
    except EditorialError as e:
        print(f"🛑 СТОП-КРАН КАЧЕСТВА: публикация в Дзен отменена — {e}")
        telegram_notifier.send_error_notification(
            f"🛑 Стоп-кран качества Дзена: выпуск отменён, чтобы не публиковать слабый текст.\nПричина: {e}"
        )
        sys.exit(1)
    except Exception as e:
        print(f"Критическая ошибка при генерации статьи: {e}")
        telegram_notifier.send_error_notification(f"❌ Ошибка генерации статьи Дзена: {e}")
        sys.exit(1)

    # 3. Генерация журнальных визуалов (Leonardo Lucid Origin / FLUX.2 Dev + Т—Ж схемы) + Vision Gate
    print("\n--- ЭТАП 3: ГЕНЕРАЦИЯ ВИЗУАЛОВ И VISION-ПРОВЕРКА ---")
    try:
        image_path, inline_images = image_generator.generate_article_visuals(article_data)
    except Exception as e:
        print(f"🛑 СТОП-КРАН ВИЗУАЛА: не удалось подготовить качественные картинки ({e})")
        telegram_notifier.send_error_notification(
            f"🛑 Стоп-кран визуала Дзена: публикация отменена ({e})."
        )
        sys.exit(1)

    # 4. Публикация в Дзен
    print("\n--- ЭТАП 4: ПУБЛИКАЦИЯ В ДЗЕН ---")
    success = publisher.publish_to_dzen(
        article_data,
        image_path=image_path,
        headless=True,
        inline_images=inline_images,
    )

    if success:
        published_url = getattr(publisher, "LAST_PUBLISHED_URL", "") or f"https://dzen.ru/{config.CHANNEL_SLUG}"

        # 5. Архивация и создание синхронного выпуска (latest_issue.json) для Telegram и VK с реальным URL статьи
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        archive_file = config.ARCHIVE_DIR / f"post_{timestamp}.json"
        archive_data = {
            "timestamp": timestamp,
            "published_url": published_url,
            "article": article_data,
            "analytics_data": analytics_data,
            "image_path": str(image_path.name) if image_path else None,
            "inline_images": [p.name for p in inline_images],
        }
        with open(archive_file, "w", encoding="utf-8") as f:
            json.dump(archive_data, f, indent=2, ensure_ascii=False)
        print(f"Архив статьи сохранён: {archive_file}")

        issue = create_sync_issue_from_dzen(
            article_data,
            dzen_url=published_url,
            rubric=article_data.get("rubric") or "tool_review",
            path=config.LATEST_ISSUE_FILE,
        )
        print(f"🔗 Синхронный выпуск сохранён для Telegram и VK: {issue.issue_id} -> {issue.dzen_url}")

        memory.record(
            title=article_data["title"],
            url=article_data.get("source_url") or published_url,
            keywords=article_data.get("keywords") or article_data.get("tags") or [],
            channel="dzen",
            topic_key=article_data.get("topic_key"),
        )
        print("\n" + "=" * 60)
        print(f"ПУБЛИКАЦИЯ В ДЗЕН УСПЕШНО ЗАВЕРШЕНА! URL: {published_url}")
        print("=" * 60)

        screenshot_path = config.BASE_DIR / "latest_publication.png"
        telegram_notifier.send_telegram_notification(
            title=f"{article_data['title']}\n🔗 {published_url}",
            tags=article_data.get("tags", []),
            screenshot_path=screenshot_path,
        )

        for temp_img in [image_path, *inline_images]:
            if temp_img and Path(temp_img).exists():
                try:
                    Path(temp_img).unlink()
                except Exception:
                    pass
    else:
        print("\nПроизошла ошибка при публикации в Дзен. Проверьте логи и скриншот ошибки.")
        sys.exit(1)


if __name__ == "__main__":
    main()
