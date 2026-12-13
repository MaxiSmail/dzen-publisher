import json
from pathlib import Path
from typing import Any, Dict, Optional

from bs4 import BeautifulSoup

import config
from neuro_core.models import ScoutItem
from neuro_core.scout import Scout
from neuro_core.topic_memory import TopicMemory


def load_history(history_file: Optional[Path] = None) -> list:
    target = Path(history_file) if history_file else config.HISTORY_FILE
    if target.exists():
        try:
            with open(target, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception as e:
            print(f"Ошибка чтения истории: {e}")
            return []
    return []


def save_history(history: list, history_file: Optional[Path] = None) -> None:
    target = Path(history_file) if history_file else config.HISTORY_FILE
    try:
        with open(target, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Ошибка сохранения истории: {e}")


def clean_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    return soup.get_text(separator=" ", strip=True)


def _scout_item_to_article_dict(item: ScoutItem) -> Dict[str, Any]:
    return {
        "title": item.title,
        "link": item.url,
        "content": item.summary or "; ".join(item.facts),
        "source": item.source,
        "facts": item.facts,
        "keywords": item.keywords,
        "score": item.score,
        "scout_item": item,
    }


def fetch_latest_unposted_article(
    *,
    sources_override: Optional[list[ScoutItem | dict[str, Any]]] = None,
    topic_memory: Optional[TopicMemory] = None,
    history_file: Optional[Path] = None,
    enable_gemini_grounding: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Отбирает лучший свежий материал через мульти-источниковый neuro_core.Scout
    (RSS + GitHub + Hacker News + Product Hunt) с фильтрацией по TopicMemory и posted_history.json.
    """
    memory = topic_memory or TopicMemory(config.TOPIC_MEMORY_FILE)
    target_history = Path(history_file) if history_file else config.HISTORY_FILE
    memory.ingest_legacy_posted_history(target_history, channel="telegram")

    scout = Scout(topic_memory=memory)
    candidates = scout.discover(
        limit=5,
        sources_override=sources_override,
        enable_gemini_grounding=enable_gemini_grounding,
        deduplicate=True,
    )
    if not candidates:
        print("Новых необработанных статей не найдено.")
        return None

    best = candidates[0]
    print(f"Скаут выбрал лучший материал (score={best.score}, source={best.source}): '{best.title}' ({best.url})")
    return _scout_item_to_article_dict(best)


if __name__ == "__main__":
    article = fetch_latest_unposted_article()
    if article:
        print("Успех:", article["title"], f"[{article['source']}]")
    else:
        print("Ничего не найдено.")
