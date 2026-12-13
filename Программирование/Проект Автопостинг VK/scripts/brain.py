import json
import sys
from typing import Any, Iterable, Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

import config  # noqa: E402
from neuro_core.editorial import EditorialError, EditorialPipeline, LLMCallable  # noqa: E402
from neuro_core.models import ChannelType, EditorialDraft, ScoutItem  # noqa: E402
from neuro_core.topic_memory import TopicMemory  # noqa: E402
from neuro_core.validator import validate_draft  # noqa: E402


def _article_to_scout_item(article_data: dict[str, Any]) -> ScoutItem:
    existing = article_data.get("scout_item")
    if isinstance(existing, ScoutItem):
        return existing
    title = str(article_data.get("title") or "").strip()
    link = str(article_data.get("link") or "").strip()
    content = str(article_data.get("content") or "").strip()
    facts = list(article_data.get("facts") or [])
    if not facts and content:
        facts = [content[:400]]
    return ScoutItem(
        title=title,
        url=link,
        source=str(article_data.get("source") or "rss:curated"),
        summary=content[:420],
        facts=facts,
        keywords=list(article_data.get("keywords") or []),
        language="ru",
    )


def draft_to_vk_dict(draft: EditorialDraft) -> dict[str, Any]:
    return {
        "title": draft.title,
        "formatted_text": draft.assembled_text or draft.body,
        "image_prompt": draft.image_prompt,
        "tags": draft.tags or ["нейросети", "автоматизация", "промпты"],
        "poll_question": draft.poll_question or None,
        "poll_options": draft.poll_options or None,
        "visuals": [v.model_dump(mode="json") for v in draft.visuals],
        "source_url": draft.source_url,
        "topic_key": draft.topic_key,
        "keywords": draft.keywords,
        "model_used": draft.model_used,
    }


def _generate_vk_via_core(
    scout_item: ScoutItem,
    *,
    topic_memory: Optional[TopicMemory] = None,
    llm_fn: Optional[LLMCallable] = None,
    use_llm_critic: bool = True,
    exclude_memory_channels: Optional[Iterable[str]] = None,
) -> dict[str, Any]:
    if not llm_fn and not config.GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY не задан в .env!")

    memory = topic_memory or TopicMemory(config.TOPIC_MEMORY_FILE)
    pipeline = EditorialPipeline(topic_memory=memory, llm_fn=llm_fn)

    try:
        draft = pipeline.generate(
            scout_item,
            ChannelType.VK,
            use_llm_critic=use_llm_critic,
            strict_length=True,
            raise_on_failure=True,
            exclude_memory_channels=exclude_memory_channels,
        )
    except EditorialError as exc:
        print(f"⚠️ Предупреждение редакции VK ({exc}); выполняем мягкую валидацию...")
        draft = pipeline.generate(
            scout_item,
            ChannelType.VK,
            use_llm_critic=False,
            strict_length=False,
            raise_on_failure=False,
            exclude_memory_channels=exclude_memory_channels,
        )

    check = validate_draft(draft, strict_length=False, sanitize=True)
    if not check.ok:
        print(f"ℹ️ Замечания валидатора VK: {check.violations}")
    return draft_to_vk_dict(draft)


def generate_post_from_rss(
    article_data: dict[str, Any],
    *,
    topic_memory: Optional[TopicMemory] = None,
    llm_fn: Optional[LLMCallable] = None,
    use_llm_critic: bool = True,
) -> dict[str, Any]:
    """Генерация практического поста для ВК на основе материала Scout/RSS через neuro_core."""
    scout_item = _article_to_scout_item(article_data)
    print(f"Запрос к редакции VK (RSS/Scout): '{scout_item.title}'...")
    res = _generate_vk_via_core(
        scout_item,
        topic_memory=topic_memory,
        llm_fn=llm_fn,
        use_llm_critic=use_llm_critic,
    )
    link = scout_item.url
    if link and link not in res["formatted_text"]:
        res["formatted_text"] += f"\n\n🔗 Первоисточник: {link}"
    return res


def adapt_dzen_article_to_vk(
    dzen_title: str,
    dzen_content: str,
    *,
    dzen_url: str = "",
    keywords: Optional[list[str]] = None,
    topic_memory: Optional[TopicMemory] = None,
    llm_fn: Optional[LLMCallable] = None,
    use_llm_critic: bool = True,
) -> dict[str, Any]:
    """Адаптация статьи из Дзена под формат ВКонтакте (чистый текст, карусель 1080x1080, без HTML/>>>/вопросов)."""
    clean_body = (
        dzen_content.replace("[PROMPT]", "Промпт:\n")
        .replace("[/PROMPT]", "")
        .replace("## ", "")
    )
    facts = [
        line.strip()
        for line in clean_body.splitlines()
        if len(line.strip()) >= 28 and not line.strip().startswith("[[VISUAL_")
    ][:5]
    if not facts:
        facts = [f"Материал Дзен-канала «НейроСети 2026»: {dzen_title}"]

    scout_item = ScoutItem(
        title=dzen_title,
        url=dzen_url or "https://dzen.ru/neuro_hacks_ai",
        source="dzen_archive",
        summary=clean_body[:420],
        facts=facts,
        keywords=keywords or ["нейросети", "дзен", "промпты", "автоматизация"],
        language="ru",
    )
    print(f"Адаптация Дзен-статьи для ВКонтакте: '{dzen_title}'...")
    return _generate_vk_via_core(
        scout_item,
        topic_memory=topic_memory,
        llm_fn=llm_fn,
        use_llm_critic=use_llm_critic,
        exclude_memory_channels={"dzen"},
    )


if __name__ == "__main__":
    test_article = {
        "title": "Локальные ИИ-агенты и MCP в автоматизации рабочих задач",
        "link": "https://example.com/mcp-agents",
        "content": "Разбираем практический пайплайн подключения MCP-инструментов к локальному редактору кода.",
    }
    try:
        res = generate_post_from_rss(test_article)
        print(json.dumps(res, indent=2, ensure_ascii=False))
    except Exception as e:
        print("Ошибка при тестировании:", e)
