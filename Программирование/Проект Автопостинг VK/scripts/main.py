import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import feedparser
from bs4 import BeautifulSoup

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

import config  # noqa: E402
import brain  # noqa: E402
import image_gen  # noqa: E402
import publisher  # noqa: E402
import video_clips_generator  # noqa: E402
from neuro_core.models import ScoutItem  # noqa: E402
from neuro_core.scout import Scout  # noqa: E402
from neuro_core.topic_memory import TopicMemory, normalize_title, normalize_url  # noqa: E402


def load_history(history_file: Optional[Path] = None) -> list:
    target = Path(history_file) if history_file else config.HISTORY_FILE
    if target.exists():
        try:
            with open(target, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception as e:
            print(f"Ошибка чтения истории публикаций VK: {e}")
            return []
    return []


def save_history(history: list, history_file: Optional[Path] = None) -> None:
    target = Path(history_file) if history_file else config.HISTORY_FILE
    try:
        with open(target, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Ошибка сохранения истории публикаций VK: {e}")


def migrate_and_extract_seen(history: list) -> tuple[list[dict[str, Any]], set[str], set[str]]:
    """
    Мигрирует устаревший posted_history.json (list[str | dict]) в структурированный формат
    без потери ранее сохранённых URL и заголовков.
    """
    normalized_entries: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    seen_keys: set[str] = set()

    for item in history:
        if isinstance(item, str):
            val = item.strip()
            if not val:
                continue
            norm_u = normalize_url(val) if val.startswith("http") else ""
            if norm_u:
                seen_urls.add(norm_u)
            seen_keys.add(val)
            normalized_entries.append(
                {
                    "url": val if val.startswith("http") else "",
                    "key": val,
                    "title": val,
                    "mode": "legacy",
                    "published_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                }
            )
        elif isinstance(item, dict):
            url = str(item.get("url") or "").strip()
            key = str(item.get("key") or url or item.get("title") or "").strip()
            title = str(item.get("title") or key).strip()
            if url:
                seen_urls.add(normalize_url(url))
            if key:
                seen_keys.add(key)
            if title:
                seen_keys.add(normalize_title(title))
            normalized_entries.append(
                {
                    "url": url,
                    "key": key,
                    "title": title,
                    "mode": str(item.get("mode") or "vk"),
                    "published_at": str(
                        item.get("published_at")
                        or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
                    ),
                }
            )

    return normalized_entries, seen_urls, seen_keys


def record_vk_history(
    *,
    url: str = "",
    key: str = "",
    title: str = "",
    mode: str = "vk",
    history_file: Optional[Path] = None,
    topic_memory: Optional[TopicMemory] = None,
    keywords: Optional[list[str]] = None,
    topic_key: Optional[str] = None,
) -> None:
    """Обновляет posted_history.json (мигрируя legacy list[str]) и TopicMemory."""
    raw_history = load_history(history_file)
    entries, seen_urls, seen_keys = migrate_and_extract_seen(raw_history)

    norm_u = normalize_url(url) if url else ""
    entry_key = key or url or normalize_title(title)
    if (norm_u and norm_u in seen_urls) or (entry_key and entry_key in seen_keys):
        save_history(entries, history_file)
        return

    entries.append(
        {
            "url": url,
            "key": entry_key,
            "title": title or entry_key,
            "mode": mode,
            "published_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        }
    )
    save_history(entries, history_file)

    memory = topic_memory or TopicMemory(config.TOPIC_MEMORY_FILE)
    memory.record(
        title=title or entry_key,
        url=url,
        keywords=keywords or [],
        channel="vk",
        topic_key=topic_key,
    )


def clean_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    return soup.get_text(separator=" ", strip=True)


def find_latest_unadapted_dzen_archive(
    archive_dir: Optional[Path] = None,
    history_file: Optional[Path] = None,
) -> Optional[dict[str, Any]]:
    """
    Проверяет локальный архив Дзена (.agents/skills/dzen_publisher/scripts/archive/*.json),
    закоммиченный из dzen_publisher.yml, чтобы адаптировать свежую статью для VK без зависимости от RSS.
    """
    target_dir = Path(archive_dir) if archive_dir else config.DZEN_ARCHIVE_DIR
    if not target_dir.is_dir():
        return None

    _, seen_urls, seen_keys = migrate_and_extract_seen(load_history(history_file))

    for json_file in sorted(target_dir.glob("post_*.json"), reverse=True):
        try:
            payload = json.loads(json_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        article = payload.get("article")
        if not isinstance(article, dict):
            continue
        title = str(article.get("title") or "").strip()
        content = str(article.get("content") or "").strip()
        if not title or not content:
            continue

        archive_key = f"dzen_archive:{json_file.stem}"
        norm_title = normalize_title(title)
        src_url = str(article.get("source_url") or "").strip()
        if archive_key in seen_keys or norm_title in seen_keys:
            continue
        if src_url and normalize_url(src_url) in seen_urls:
            continue

        return {
            "archive_key": archive_key,
            "title": title,
            "content": content,
            "tags": list(article.get("tags") or []),
            "source_url": src_url,
            "file": str(json_file),
        }
    return None


def _publish_vk_post_with_visuals(
    post_data: dict[str, Any],
    *,
    use_carousel: bool = True,
) -> bool:
    image_paths: list[Path] = []
    if use_carousel:
        try:
            image_paths = image_gen.generate_carousel_images(post_data)
        except Exception as exc:
            print(f"⚠️ Ошибка генерации карусели VK ({exc}); пробуем одиночную обложку...")

    if not image_paths:
        try:
            cover, _ = image_gen.generate_image(
                post_data["image_prompt"],
                title=post_data.get("title", ""),
            )
            if cover:
                image_paths = [cover]
        except Exception as e:
            print(f"Ошибка вызова генератора обложки: {e}")

    poll_q = post_data.get("poll_question")
    poll_opts = post_data.get("poll_options")
    success = publisher.publish_to_vk(
        post_data["formatted_text"],
        image_paths=image_paths,
        poll_question=poll_q,
        poll_options=poll_opts,
    )

    if success:
        for img in image_paths:
            if img and Path(img).exists():
                try:
                    Path(img).unlink()
                except Exception:
                    pass
    return success


def run_mode_own_rss(
    *,
    sources_override: Optional[list[ScoutItem | dict[str, Any]]] = None,
    topic_memory: Optional[TopicMemory] = None,
    history_file: Optional[Path] = None,
    llm_fn=None,
) -> bool:
    print("\n--- ЗАПУСК ПУБЛИКАЦИИ VK ПО МУЛЬТИИСТОЧНИКОВОМУ SCOUT ---")
    target_history = Path(history_file) if history_file else config.HISTORY_FILE
    memory = topic_memory or TopicMemory(config.TOPIC_MEMORY_FILE)
    memory.ingest_legacy_posted_history(target_history, channel="vk")

    scout = Scout(topic_memory=memory)
    candidates = scout.discover(
        limit=5,
        sources_override=sources_override,
        enable_gemini_grounding=bool(config.GEMINI_API_KEY and sources_override is None),
        deduplicate=True,
    )
    if not candidates:
        print("Свежих необработанных новостей для VK не найдено.")
        return False

    best = candidates[0]
    selected_article = {
        "title": best.title,
        "link": best.url,
        "content": best.summary or "; ".join(best.facts),
        "source": best.source,
        "facts": best.facts,
        "keywords": best.keywords,
        "scout_item": best,
    }
    print(f"Скаут выбрал материал (score={best.score}, source={best.source}): '{best.title}'")

    try:
        post_data = brain.generate_post_from_rss(
            selected_article,
            topic_memory=memory,
            llm_fn=llm_fn,
        )
    except Exception as e:
        print(f"ИИ-генерация VK-поста провалилась: {e}")
        return False

    success = _publish_vk_post_with_visuals(post_data, use_carousel=True)
    if success:
        record_vk_history(
            url=best.url,
            key=best.url,
            title=post_data.get("title") or best.title,
            mode="own_rss",
            history_file=target_history,
            topic_memory=memory,
            keywords=post_data.get("keywords") or best.keywords,
            topic_key=post_data.get("topic_key"),
        )
        print("Публикация VK с каруселью и опросом успешно завершена!")
    return success


def run_mode_dzen_adaptation(
    *,
    archive_dir: Optional[Path] = None,
    history_file: Optional[Path] = None,
    topic_memory: Optional[TopicMemory] = None,
    sources_override: Optional[list[ScoutItem | dict[str, Any]]] = None,
    llm_fn=None,
) -> bool:
    print("\n--- ЗАПУСК АДАПТАЦИИ СТАТЬИ ДЗЕНА ДЛЯ VK ---")
    target_history = Path(history_file) if history_file else config.HISTORY_FILE
    memory = topic_memory or TopicMemory(config.TOPIC_MEMORY_FILE)
    memory.ingest_legacy_posted_history(target_history, channel="vk")

    # 1. Приоритет: локальный архив Дзена (надежный CI handoff без SSO)
    archived = find_latest_unadapted_dzen_archive(archive_dir=archive_dir, history_file=target_history)
    if archived:
        print(f"Обнаружена свежая статья в локальном архиве Дзена: '{archived['title']}'")
        try:
            post_data = brain.adapt_dzen_article_to_vk(
                archived["title"],
                archived["content"][:3500],
                dzen_url="https://dzen.ru/neuro_hacks_ai",
                keywords=archived["tags"],
                topic_memory=memory,
                llm_fn=llm_fn,
            )
        except Exception as e:
            print(f"ИИ-адаптация статьи Дзена провалилась: {e}")
            return False

        success = _publish_vk_post_with_visuals(post_data, use_carousel=True)
        if success:
            record_vk_history(
                url=archived["source_url"],
                key=archived["archive_key"],
                title=archived["title"],
                mode="dzen_adaptation",
                history_file=target_history,
                topic_memory=memory,
                keywords=archived["tags"],
                topic_key=post_data.get("topic_key"),
            )
            print("Публикация адаптированной статьи Дзена (из архива) во ВКонтакте завершена!")
        return success

    # 2. Резерв: RSS Дзена
    print(f"Новых неадаптированных статей в локальном архиве нет. Проверяем RSS Дзена: {config.DZEN_CHANNEL_RSS}...")
    try:
        feed = feedparser.parse(config.DZEN_CHANNEL_RSS)
    except Exception as e:
        print(f"Ошибка парсинга RSS Дзена: {e}")
        feed = None

    if feed and getattr(feed, "entries", None):
        latest_entry = feed.entries[0]
        link = latest_entry.get("link", "")
        title = latest_entry.get("title", "")
        summary_raw = latest_entry.get("summary", "") or latest_entry.get("description", "") or latest_entry.get("content", "")
        _, seen_urls, seen_keys = migrate_and_extract_seen(load_history(target_history))

        if link and normalize_url(link) not in seen_urls and link not in seen_keys:
            content_clean = clean_html(summary_raw)
            print(f"Обнаружена новая статья в RSS Дзена для адаптации: '{title}'")
            try:
                post_data = brain.adapt_dzen_article_to_vk(
                    title,
                    content_clean[:3000],
                    dzen_url=link,
                    topic_memory=memory,
                    llm_fn=llm_fn,
                )
            except Exception as e:
                print(f"ИИ-адаптация RSS-статьи Дзена провалилась: {e}")
                return False

            success = _publish_vk_post_with_visuals(post_data, use_carousel=True)
            if success:
                record_vk_history(
                    url=link,
                    key=link,
                    title=title,
                    mode="dzen_adaptation",
                    history_file=target_history,
                    topic_memory=memory,
                    keywords=post_data.get("keywords"),
                    topic_key=post_data.get("topic_key"),
                )
            return success

    # 3. Автоматический переход на свежие материалы Scout
    print("Лента Дзена пуста или все статьи уже адаптированы. Переключаемся на Scout (own_rss)...")
    return run_mode_own_rss(
        sources_override=sources_override,
        topic_memory=memory,
        history_file=target_history,
        llm_fn=llm_fn,
    )


def run_mode_video(
    *,
    archive_dir: Optional[Path] = None,
    history_file: Optional[Path] = None,
    topic_memory: Optional[TopicMemory] = None,
    sources_override: Optional[list[ScoutItem | dict[str, Any]]] = None,
    offline_tts: bool = False,
) -> bool:
    """Генерирует вертикальное видео 9:16 (MP4) и публикует клип на стену VK."""
    print("\n--- ЗАПУСК ГЕНЕРАЦИИ И ПУБЛИКАЦИИ ВЕРТИКАЛЬНОГО ВИДЕО VK (9:16) ---")
    target_history = Path(history_file) if history_file else config.HISTORY_FILE
    memory = topic_memory or TopicMemory(config.TOPIC_MEMORY_FILE)

    topic_title = "Практические промпты и ИИ-пайплайны 2026"
    source_url = ""
    key = ""

    archived = find_latest_unadapted_dzen_archive(archive_dir=archive_dir, history_file=target_history)
    if archived:
        topic_title = archived["title"]
        key = f"video:{archived['archive_key']}"
    else:
        scout = Scout(topic_memory=memory)
        items = scout.discover(limit=3, sources_override=sources_override, deduplicate=True)
        if items:
            topic_title = items[0].title
            source_url = items[0].url
            key = f"video:{items[0].url}"

    video_info = video_clips_generator.generate_vk_clip_video(
        topic_title,
        offline_tts=offline_tts,
    )
    mp4_path = Path(video_info["mp4_path"])
    caption = (
        f"🎬 {video_info['title']}\n\n"
        "Короткий практический разбор по шагам. "
        "Шпаргалки, документы промптов и видео публикуем в Telegram-канале @neuro_tech2026: https://t.me/neuro_tech2026\n"
        "Подробные статьи — в Дзене: https://dzen.ru/neuro_hacks_ai\n\n"
        "#нейросети #автоматизация #промпты #vkклипы"
    )
    success = publisher.publish_to_vk(
        caption,
        video_path=mp4_path,
        video_title=video_info["title"],
    )
    if success:
        record_vk_history(
            url=source_url,
            key=key or f"video:{topic_title[:40]}",
            title=video_info["title"],
            mode="video",
            history_file=target_history,
            topic_memory=memory,
            keywords=video_info.get("tags"),
        )
    return success


def run_mode_auto(
    *,
    archive_dir: Optional[Path] = None,
    history_file: Optional[Path] = None,
    topic_memory: Optional[TopicMemory] = None,
    sources_override: Optional[list[ScoutItem | dict[str, Any]]] = None,
    llm_fn=None,
) -> bool:
    """
    Умный режим auto: сначала проверяет свежую неадаптированную статью из Дзена (локальный архив),
    иначе подбирает лучший свежий материал через Scout.
    """
    archived = find_latest_unadapted_dzen_archive(archive_dir=archive_dir, history_file=history_file)
    if archived:
        return run_mode_dzen_adaptation(
            archive_dir=archive_dir,
            history_file=history_file,
            topic_memory=topic_memory,
            sources_override=sources_override,
            llm_fn=llm_fn,
        )
    return run_mode_own_rss(
        sources_override=sources_override,
        topic_memory=topic_memory,
        history_file=history_file,
        llm_fn=llm_fn,
    )


def main():
    parser = argparse.ArgumentParser(description="Автопостинг сообщества ВКонтакте на базе ИИ")
    parser.add_argument(
        "--mode",
        choices=["auto", "own_rss", "dzen_adaptation", "video"],
        default="auto",
        help="Режим работы: auto, own_rss, dzen_adaptation или video",
    )
    args = parser.parse_args()

    if args.mode == "auto":
        run_mode_auto()
    elif args.mode == "own_rss":
        run_mode_own_rss()
    elif args.mode == "dzen_adaptation":
        run_mode_dzen_adaptation()
    elif args.mode == "video":
        run_mode_video()


if __name__ == "__main__":
    main()
