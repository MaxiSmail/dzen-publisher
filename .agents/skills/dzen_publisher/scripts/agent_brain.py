import json
import random
import sys
from typing import Any, Callable, Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

import config  # noqa: E402
from neuro_core.editorial import EditorialError, EditorialPipeline, LLMCallable  # noqa: E402
from neuro_core.models import ChannelType, EditorialDraft, ScoutItem  # noqa: E402
from neuro_core.scout import Scout, get_rubric_for_date  # noqa: E402
from neuro_core.topic_memory import TopicMemory  # noqa: E402


def _fallback_scout_item(analytics_data: Optional[dict] = None, rubric: str | None = None) -> ScoutItem:
    """Формирует базовый ScoutItem из широких редакционных тем, если внешние источники недоступны."""
    active_rubric = rubric or get_rubric_for_date()
    base_category = random.choice(config.TOPICS)
    facts = [
        f"Фокус разбора: {base_category}",
        "Аудитория: обычные специалисты, менеджеры и предприниматели, которым нужны понятные рабочие сценарии без перегруза программистским жаргоном.",
    ]
    if analytics_data and analytics_data.get("recommendations"):
        facts.extend(str(r) for r in analytics_data["recommendations"][:2])
    return ScoutItem(
        title=base_category,
        url="",
        source="editorial:curated_topics",
        summary=base_category,
        facts=facts,
        keywords=["нейросети", "промпты", "работа", "практика"],
        language="ru",
        rubric=active_rubric,
    )


def draft_to_article_dict(draft: EditorialDraft) -> dict[str, Any]:
    """Преобразует EditorialDraft в совместимый словарь статьи Дзена."""
    content = draft.assembled_text or draft.body
    return {
        "title": draft.title,
        "content": content,
        "image_prompt": draft.image_prompt,
        "tags": draft.tags or ["нейросети", "ии", "промпты", "практика", "работа"],
        "visuals": [v.model_dump(mode="json") for v in draft.visuals],
        "source_url": draft.source_url,
        "rubric": draft.rubric,
        "ready_prompt": draft.ready_prompt,
        "takeaways": draft.takeaways,
        "topic_key": draft.topic_key,
        "keywords": draft.keywords,
        "model_used": draft.model_used,
    }


def generate_article(
    analytics_data: Optional[dict] = None,
    *,
    scout_item: Optional[ScoutItem] = None,
    rubric: Optional[str] = None,
    topic_memory: Optional[TopicMemory] = None,
    llm_fn: Optional[LLMCallable] = None,
    sources_override: Optional[list[ScoutItem | dict[str, Any]]] = None,
    use_llm_critic: bool = True,
    strict_stop_gate: bool = True,
) -> dict[str, Any]:
    """
    Генерирует живую авторскую статью для Дзена через neuro_core (Scout + Editor + Strict Critic + Validator).
    При strict_stop_gate=True НЕ публикует брак: при провале качества выбрасывает EditorialError.
    """
    if not llm_fn and not config.GEMINI_API_KEY and not (config.CF_ACCOUNT_ID and config.CF_API_TOKEN):
        raise ValueError("Критическая ошибка: не заданы GEMINI_API_KEY или Cloudflare Workers AI в .env!")

    memory = topic_memory or TopicMemory(config.TOPIC_MEMORY_FILE)
    memory.ingest_dzen_archive(config.ARCHIVE_DIR)
    active_rubric = rubric or get_rubric_for_date()

    selected = scout_item
    if selected is None:
        scout = Scout(topic_memory=memory)
        candidates = scout.discover(
            limit=3,
            rubric=active_rubric,
            sources_override=sources_override,
            enable_gemini_grounding=bool(config.GEMINI_API_KEY and sources_override is None),
            deduplicate=True,
        )
        selected = candidates[0] if candidates else _fallback_scout_item(analytics_data, rubric=active_rubric)

    if analytics_data and analytics_data.get("recommendations"):
        rec_facts = [f"Ориентир аналитики канала: {r}" for r in analytics_data["recommendations"][:2]]
        selected = selected.model_copy(
            update={"facts": list(dict.fromkeys([*selected.facts, *rec_facts]))}
        )

    print(f"Запуск авторской редакции Дзена [{selected.rubric}]: {selected.title}...")
    pipeline = EditorialPipeline(topic_memory=memory, llm_fn=llm_fn)

    draft = pipeline.generate(
        selected,
        ChannelType.DZEN,
        use_llm_critic=use_llm_critic,
        strict_length=True,
        raise_on_failure=strict_stop_gate,
    )

    article_data = draft_to_article_dict(draft)
    print(
        f"Статья Дзена готова ({article_data['model_used']}): "
        f"'{article_data['title']}' (визуалов: {len(article_data['visuals'])})"
    )
    return article_data


if __name__ == "__main__":
    try:
        article = generate_article()
        print(json.dumps(article, indent=2, ensure_ascii=False))
    except Exception as e:
        print(f"Ошибка при тесте: {e}")
