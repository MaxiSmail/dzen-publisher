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
from neuro_core.topic_memory import TopicMemory  # noqa: E402


def run_autopilot():
    print("=" * 60)
    print("ЗАПУСК АВТОНОМНОГО Telegram-ПОСТИНГА")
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

    # 4. Публикация в Telegram строго единым sendPhoto (с inline-кнопкой лид-магнита)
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


if __name__ == "__main__":
    run_autopilot()
