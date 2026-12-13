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
from neuro_core.topic_memory import TopicMemory  # noqa: E402


def main():
    print("=" * 60)
    print("ЗАПУСК ДЗЕН-АГЕНТА: ИИ-ДИРЕКТОР КАНАЛА (С TELEGRAM УВЕДОМЛЕНИЯМИ)")
    print("=" * 60)

    if "--random-delay" in sys.argv:
        delay_minutes = random.randint(2, 35)
        print(f"Имитация естественного графика человека: выдерживаем паузу {delay_minutes} мин. перед открытием браузера...")
        time.sleep(delay_minutes * 60)

    # 1. Проверяем наличие ключа Gemini API (считывается как из .env, так и напрямую из Secrets на GitHub)
    if not config.GEMINI_API_KEY or config.GEMINI_API_KEY == "your_gemini_api_key_here":
        print("Ошибка: GEMINI_API_KEY не установлен!")
        sys.exit(1)

    memory = TopicMemory(config.TOPIC_MEMORY_FILE)
    memory.ingest_dzen_archive(config.ARCHIVE_DIR)

    # 2. Сбор аналитики
    print("\n--- ЭТАП 1: СБОР И АНАЛИЗ СТАТИСТИКИ КАНАЛА ---")
    analytics_data = {}
    try:
        analytics_data = analytics.collect_analytics()
    except Exception as e:
        print(f"Не удалось собрать аналитику (продолжаем в стандартном режиме): {e}")

    # 3. Генерация статьи (Scout + Pro Editorial + Critic + Validator)
    print("\n--- ЭТАП 2: МУЛЬТИАГЕНТНАЯ ГЕНЕРАЦИЯ СТАТЬИ ---")
    try:
        article_data = agent_brain.generate_article(analytics_data=analytics_data, topic_memory=memory)
    except Exception as e:
        print(f"Критическая ошибка при генерации статьи: {e}")
        sys.exit(1)

    # 4. Генерация комплекта визуалов (обложка + 1-2 встроенные схемы) и Vision Gate
    print("\n--- ЭТАП 3: ГЕНЕРАЦИЯ ВИЗУАЛОВ И VISION-ПРОВЕРКА ---")
    image_path = None
    inline_images: list[Path] = []
    try:
        image_path, inline_images = image_generator.generate_article_visuals(article_data)
    except Exception as e:
        print(f"Предупреждение при генерации комплекта визуалов ({e}); пробуем одиночную обложку...")
        if article_data.get("image_prompt"):
            try:
                image_path = image_generator.generate_and_download_image(
                    article_data["image_prompt"],
                    filename_prefix="dzen_cover",
                )
            except Exception as cover_err:
                print(f"Не удалось сгенерировать обложку: {cover_err}")

    # 5. Архивация (для истории и передачи свежей статьи в VK CI handoff)
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    archive_file = config.ARCHIVE_DIR / f"post_{timestamp}.json"
    archive_data = {
        "timestamp": timestamp,
        "article": article_data,
        "analytics_data": analytics_data,
        "image_path": str(image_path.name) if image_path else None,
        "inline_images": [p.name for p in inline_images],
    }
    with open(archive_file, "w", encoding="utf-8") as f:
        json.dump(archive_data, f, indent=2, ensure_ascii=False)
    print(f"Резервная копия статьи сохранена в архив: {archive_file}")

    # 6. Публикация
    print("\n--- ЭТАП 4: ЧЕЛОВЕЧЕСКАЯ ПУБЛИКАЦИЯ В ДЗЕН ---")
    success = publisher.publish_to_dzen(
        article_data,
        image_path=image_path,
        headless=True,
        inline_images=inline_images,
    )

    if success:
        memory.record(
            title=article_data["title"],
            url=article_data.get("source_url") or "",
            keywords=article_data.get("keywords") or article_data.get("tags") or [],
            channel="dzen",
            topic_key=article_data.get("topic_key"),
        )
        print("\n" + "=" * 60)
        print("ПРОЦЕСС ПУБЛИКАЦИИ УСПЕШНО ЗАВЕРШЕН!")
        print("=" * 60)

        # 7. Отправка Telegram уведомления
        screenshot_path = config.BASE_DIR / "latest_publication.png"
        telegram_notifier.send_telegram_notification(
            title=article_data["title"],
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
