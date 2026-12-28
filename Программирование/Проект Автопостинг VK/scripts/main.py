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
from neuro_core.editorial import EditorialError  # noqa: E402
from neuro_core.models import ScoutItem  # noqa: E402
from neuro_core.scout import Scout  # noqa: E402
from neuro_core.sync_issue import load_latest_issue, mark_issue_published  # noqa: E402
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
            "published_url": str(payload.get("published_url") or "https://dzen.ru/neuro_hacks_ai"),
            "rubric": str(article.get("rubric") or "tool_review"),
            "tags": list(article.get("tags") or []),
            "source_url": src_url,
            "file": str(json_file),
        }
    return None


def _publish_vk_post_with_visuals(post_data: dict[str, Any]) -> bool:
    try:
        image_paths = image_gen.generate_carousel_images(post_data)
    except Exception as exc:
        print(f"🛑 Стоп-кран визуала VK: {exc}")
        publisher.send_vk_admin_alert(f"🛑 Стоп-кран визуала VK: не удалось подготовить картинки ({exc}).")
        return False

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


def run_mode_sync(
    *,
    issue_file: Optional[Path] = None,
    history_file: Optional[Path] = None,
    topic_memory: Optional[TopicMemory] = None,
    llm_fn=None,
) -> bool:
    """Публикует в VK нативный пост строго по свежему синхронному выпуску Дзена (latest_issue.json)."""
    target_issue_file = Path(issue_file) if issue_file else config.LATEST_ISSUE_FILE
    issue = load_latest_issue(target_issue_file)
    if not issue or issue.vk_published:
        return False

    print(f"\n--- СИНХРОНИЗАЦИЯ VK СО СВЕЖИМ ВЫПУСКОМ ДЗЕНА: '{issue.title}' ({issue.dzen_url}) ---")
    target_history = Path(history_file) if history_file else config.HISTORY_FILE
    memory = topic_memory or TopicMemory(config.TOPIC_MEMORY_FILE)
    memory.ingest_legacy_posted_history(target_history, channel="vk")

    try:
        post_data = brain.adapt_sync_issue_to_vk(
            issue,
            topic_memory=memory,
            llm_fn=llm_fn,
            strict_stop_gate=True,
        )
    except EditorialError as exc:
        print(f"🛑 СТОП-КРАН КАЧЕСТВА VK (sync): {exc}")
        publisher.send_vk_admin_alert(
            f"🛑 Стоп-кран качества отменил синхронный пост VK по теме «{issue.title}»:\n{exc}"
        )
        return False

    success = _publish_vk_post_with_visuals(post_data)
    if success:
        mark_issue_published("vk", path=target_issue_file)
        record_vk_history(
            url=issue.source_url or issue.dzen_url,
            key=f"sync_issue:{issue.issue_id}",
            title=issue.title,
            mode="sync",
            history_file=target_history,
            topic_memory=memory,
            keywords=issue.keywords or issue.tags,
            topic_key=post_data.get("topic_key"),
        )
        print("✅ Синхронная публикация в VK успешно завершена!")
    return success


def run_mode_own_rss(
    *,
    sources_override: Optional[list[ScoutItem | dict[str, Any]]] = None,
    topic_memory: Optional[TopicMemory] = None,
    history_file: Optional[Path] = None,
    llm_fn=None,
) -> bool:
    print("\n--- ЗАПУСК ПУБЛИКАЦИИ VK ПО SCOUT + РУБРИКАТОРУ ---")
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
        print("Свежих достойных тем для VK не найдено.")
        return False

    best = candidates[0]
    selected_article = {
        "title": best.title,
        "link": best.url,
        "content": best.summary or "; ".join(best.facts),
        "full_text": best.full_text or best.summary,
        "source": best.source,
        "facts": best.facts,
        "keywords": best.keywords,
        "rubric": best.rubric,
        "scout_item": best,
    }
    print(f"Скаут выбрал тему [{best.rubric}] (score={best.score}): '{best.title}'")

    try:
        post_data = brain.generate_post_from_rss(
            selected_article,
            topic_memory=memory,
            llm_fn=llm_fn,
            strict_stop_gate=True,
        )
    except EditorialError as exc:
        print(f"🛑 СТОП-КРАН КАЧЕСТВА VK: {exc}")
        publisher.send_vk_admin_alert(f"🛑 Стоп-кран качества отменил пост VK по теме «{best.title}»:\n{exc}")
        return False
    except Exception as e:
        print(f"ИИ-генерация VK-поста провалилась: {e}")
        return False

    success = _publish_vk_post_with_visuals(post_data)
    if success:
        record_vk_history(
            url=best.url,
            key=best.url or best.title,
            title=post_data.get("title") or best.title,
            mode="own_rss",
            history_file=target_history,
            topic_memory=memory,
            keywords=post_data.get("keywords") or best.keywords,
            topic_key=post_data.get("topic_key"),
        )
        print("✅ Публикация VK успешно завершена!")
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

    archived = find_latest_unadapted_dzen_archive(archive_dir=archive_dir, history_file=target_history)
    if archived:
        print(f"Обнаружена свежая статья в архиве Дзена: '{archived['title']}'")
        try:
            post_data = brain.adapt_dzen_article_to_vk(
                archived["title"],
                archived["content"][:3600],
                dzen_url=archived.get("published_url") or "https://dzen.ru/neuro_hacks_ai",
                rubric=archived.get("rubric") or "tool_review",
                keywords=archived["tags"],
                topic_memory=memory,
                llm_fn=llm_fn,
                strict_stop_gate=True,
            )
        except EditorialError as exc:
            print(f"🛑 СТОП-КРАН КАЧЕСТВА VK (archive): {exc}")
            publisher.send_vk_admin_alert(f"🛑 Стоп-кран качества отменил адаптацию Дзена в VK:\n{exc}")
            return False

        success = _publish_vk_post_with_visuals(post_data)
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
            print("✅ Адаптированная статья Дзена опубликована в VK!")
        return success

    # Резерв: RSS Дзена
    try:
        feed = feedparser.parse(config.DZEN_CHANNEL_RSS)
    except Exception:
        feed = None

    if feed and getattr(feed, "entries", None):
        latest_entry = feed.entries[0]
        link = latest_entry.get("link", "")
        title = latest_entry.get("title", "")
        summary_raw = latest_entry.get("summary", "") or latest_entry.get("description", "")
        _, seen_urls, seen_keys = migrate_and_extract_seen(load_history(target_history))

        if link and normalize_url(link) not in seen_urls and link not in seen_keys:
            try:
                post_data = brain.adapt_dzen_article_to_vk(
                    title,
                    clean_html(summary_raw)[:3000],
                    dzen_url=link,
                    topic_memory=memory,
                    llm_fn=llm_fn,
                    strict_stop_gate=True,
                )
            except EditorialError as exc:
                publisher.send_vk_admin_alert(f"🛑 Стоп-кран качества отменил пост VK (RSS Дзена):\n{exc}")
                return False

            success = _publish_vk_post_with_visuals(post_data)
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

    return run_mode_own_rss(
        sources_override=sources_override,
        topic_memory=memory,
        history_file=target_history,
        llm_fn=llm_fn,
    )


def run_mode_auto(
    *,
    archive_dir: Optional[Path] = None,
    history_file: Optional[Path] = None,
    topic_memory: Optional[TopicMemory] = None,
    sources_override: Optional[list[ScoutItem | dict[str, Any]]] = None,
    llm_fn=None,
) -> bool:
    """
    Синхронный режим auto:
    1) Сначала проверяет свежий синхронный выпуск Дзена (latest_issue.json).
    2) Затем проверяет локальный архив Дзена.
    3) Иначе подбирает свежий материал через Scout + рубрикатор.
    """
    issue = load_latest_issue(config.LATEST_ISSUE_FILE)
    if issue and not issue.vk_published and archive_dir is None:
        return run_mode_sync(
            issue_file=config.LATEST_ISSUE_FILE,
            history_file=history_file,
            topic_memory=topic_memory,
            llm_fn=llm_fn,
        )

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
    parser = argparse.ArgumentParser(description=f"Автопостинг сообщества ВКонтакте ({config.BRAND_NAME})")
    parser.add_argument(
        "--mode",
        choices=["auto", "sync", "own_rss", "dzen_adaptation"],
        default="auto",
        help="Режим: auto, sync (по свежему выпуску Дзена), own_rss, dzen_adaptation",
    )
    args = parser.parse_args()

    if args.mode == "sync":
        ok = run_mode_sync()
    elif args.mode == "own_rss":
        ok = run_mode_own_rss()
    elif args.mode == "dzen_adaptation":
        ok = run_mode_dzen_adaptation()
    else:
        ok = run_mode_auto()

    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
