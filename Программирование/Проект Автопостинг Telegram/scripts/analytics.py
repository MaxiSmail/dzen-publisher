import json
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

import config
from neuro_core.topic_memory import TopicMemory

ANALYTICS_FILE = config.BASE_DIR / "analytics_history.json"


def load_analytics_history(analytics_file: Optional[Path] = None) -> List[Dict]:
    target = Path(analytics_file) if analytics_file else ANALYTICS_FILE
    if target.exists():
        try:
            with open(target, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception as e:
            print(f"Ошибка чтения аналитики: {e}")
            return []
    return []


def save_analytics_history(data: List[Dict], analytics_file: Optional[Path] = None) -> None:
    target = Path(analytics_file) if analytics_file else ANALYTICS_FILE
    try:
        with open(target, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Ошибка сохранения аналитики: {e}")


def record_post_event(
    title: str,
    tags: List[str],
    link: str,
    *,
    analytics_file: Optional[Path] = None,
) -> None:
    """Фиксирует факт нового поста для отслеживания динамики."""
    history = load_analytics_history(analytics_file)
    event = {
        "timestamp": int(time.time()),
        "title": title,
        "tags": tags,
        "link": link,
        "views": 0,
        "forwards": 0,
    }
    history.append(event)
    save_analytics_history(history, analytics_file)
    print("Данные публикации сохранены в аналитический модуль SMM.")


def compute_weekly_insights(
    history: Optional[List[Dict[str, Any]]] = None,
    *,
    topic_memory: Optional[TopicMemory] = None,
    now_ts: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Рассчитывает реальную статистику за неделю и динамические рекомендации
    на основе analytics_history.json и cross-channel TopicMemory.
    """
    items = history if history is not None else load_analytics_history()
    memory = topic_memory or TopicMemory(config.TOPIC_MEMORY_FILE)
    ref_ts = int(now_ts if now_ts is not None else time.time())
    week_ago = ref_ts - 7 * 86400

    weekly_items = [it for it in items if int(it.get("timestamp") or 0) >= week_ago]
    tag_counts: Counter[str] = Counter()
    weekly_tag_counts: Counter[str] = Counter()
    total_views = 0
    total_forwards = 0

    for item in items:
        for tag in item.get("tags") or []:
            tag_counts[str(tag).lower().strip()] += 1
        total_views += int(item.get("views") or 0)
        total_forwards += int(item.get("forwards") or 0)

    for item in weekly_items:
        for tag in item.get("tags") or []:
            weekly_tag_counts[str(tag).lower().strip()] += 1

    top_tags = tag_counts.most_common(3)
    top_weekly_tags = weekly_tag_counts.most_common(3)

    # Оцениваем ритм (цель для Telegram: 7 постов в неделю = 1 пост/день)
    weekly_posts = len(weekly_items)
    target_weekly = 7
    cadence_pct = round(min((weekly_posts / target_weekly) * 100.0, 100.0), 1)

    # Уникальность тем в TopicMemory
    recent_titles = memory.recent_titles(limit=20, channel="telegram")
    shared_titles = memory.recent_titles(limit=30)

    recommendations: List[str] = []
    if weekly_posts < 5:
        recommendations.append(
            f"За 7 дней вышло {weekly_posts} из {target_weekly} плановых постов ({cadence_pct}%): проверьте расписание и пул источников Scout."
        )
    else:
        recommendations.append(
            f"Ритм публикаций выдержан: {weekly_posts} постов за неделю ({cadence_pct}% от цели 1 пост/день)."
        )

    if top_weekly_tags:
        dominant_tag, dom_count = top_weekly_tags[0]
        if weekly_posts >= 3 and dom_count / max(weekly_posts, 1) >= 0.6:
            recommendations.append(
                f"Высокая концентрация тега #{dominant_tag} ({dom_count}/{weekly_posts} за неделю): расширьте долю смежных направлений (код, бизнес-кейсы, агенты)."
            )
        else:
            tags_str = ", ".join(f"#{t}" for t, _ in top_weekly_tags)
            recommendations.append(
                f"Сбалансированная тематика недели: лидируют {tags_str}."
            )
    elif top_tags:
        tags_str = ", ".join(f"#{t}" for t, _ in top_tags)
        recommendations.append(
            f"Накопленный фокус канала: {tags_str}. Запустите свежие практические разборы с кодом промптов."
        )
    else:
        recommendations.append(
            "Данных по тегам пока мало: добавляйте 3–4 точных тега к каждому посту для отслеживания отклика."
        )

    if total_forwards > 0 or total_views > 0:
        er_forward = round((total_forwards / max(total_views, 1)) * 100.0, 2)
        recommendations.append(
            f"Суммарные охваты в базе: {total_views} просмотров, {total_forwards} пересылок (коэффициент репостов {er_forward}%)."
        )
    else:
        recommendations.append(
            f"В памяти тем зафиксировано {len(shared_titles)} кросс-канальных публикаций ({len(recent_titles)} в Telegram): используйте кросс-ссылки между {config.TELEGRAM_URL} и {config.DZEN_URL} для роста подписчиков."
        )

    return {
        "total_posts": len(items),
        "weekly_posts": weekly_posts,
        "target_weekly_posts": target_weekly,
        "cadence_adherence_pct": cadence_pct,
        "top_tags": top_tags,
        "top_weekly_tags": top_weekly_tags,
        "total_views": total_views,
        "total_forwards": total_forwards,
        "memory_records_total": len(shared_titles),
        "recommendations": recommendations,
    }


def get_top_performing_topics() -> str:
    """Возвращает динамический рекомендательный контекст на основе аналитики и памяти тем."""
    insights = compute_weekly_insights()
    return " ".join(insights["recommendations"])


if __name__ == "__main__":
    print(get_top_performing_topics())
