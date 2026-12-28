import json
import sys
from typing import Any, Iterable, Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

import config  # noqa: E402
from neuro_core.editorial import EditorialError, EditorialPipeline, LLMCallable  # noqa: E402
from neuro_core.models import ChannelType, EditorialDraft, ScoutItem, SyncIssue  # noqa: E402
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
        summary=content[:500],
        full_text=str(article_data.get("full_text") or content)[:3600],
        facts=facts,
        keywords=list(article_data.get("keywords") or []),
        rubric=str(article_data.get("rubric") or "tool_review"),
        language="ru",
    )


def draft_to_vk_dict(draft: EditorialDraft) -> dict[str, Any]:
    return {
        "title": draft.title,
        "formatted_text": draft.assembled_text or draft.body,
        "post_format": draft.post_format,
        "dzen_article_url": draft.dzen_article_url,
        "image_prompt": draft.image_prompt,
        "tags": draft.tags or ["нейросети", "промпты", "работа"],
        "poll_question": draft.poll_question or None,
        "poll_options": draft.poll_options or None,
        "visuals": [v.model_dump(mode="json") for v in draft.visuals],
        "source_url": draft.source_url,
        "rubric": draft.rubric,
        "topic_key": draft.topic_key,
        "keywords": draft.keywords,
        "model_used": draft.model_used,
    }


def _generate_vk_via_core(
    scout_item: ScoutItem,
    *,
    vk_format: Optional[str] = None,
    dzen_article_url: str = "",
    topic_memory: Optional[TopicMemory] = None,
    llm_fn: Optional[LLMCallable] = None,
    use_llm_critic: bool = True,
    strict_stop_gate: bool = True,
    exclude_memory_channels: Optional[Iterable[str]] = None,
) -> dict[str, Any]:
    if not llm_fn and not config.GEMINI_API_KEY and not (config.CF_ACCOUNT_ID and config.CF_API_TOKEN):
        raise ValueError("Не заданы ключи GEMINI_API_KEY / Cloudflare Workers AI в .env!")

    memory = topic_memory or TopicMemory(config.TOPIC_MEMORY_FILE)
    pipeline = EditorialPipeline(topic_memory=memory, llm_fn=llm_fn)

    draft = pipeline.generate(
        scout_item,
        ChannelType.VK,
        post_format=vk_format,
        dzen_article_url=dzen_article_url,
        use_llm_critic=use_llm_critic,
        strict_length=True,
        raise_on_failure=strict_stop_gate,
        exclude_memory_channels=exclude_memory_channels,
    )

    check = validate_draft(draft, strict_length=False, sanitize=True)
    if not check.ok:
        print(f"ℹ️ Замечания валидатора VK: {check.violations}")
    return draft_to_vk_dict(draft)


def generate_post_from_rss(
    article_data: dict[str, Any],
    *,
    vk_format: Optional[str] = None,
    topic_memory: Optional[TopicMemory] = None,
    llm_fn: Optional[LLMCallable] = None,
    use_llm_critic: bool = True,
    strict_stop_gate: bool = True,
) -> dict[str, Any]:
    """Генерация живого поста для ВК на основе материала Scout/RSS через neuro_core."""
    scout_item = _article_to_scout_item(article_data)
    print(f"Запрос к авторской редакции VK: '{scout_item.title}'...")
    res = _generate_vk_via_core(
        scout_item,
        vk_format=vk_format,
        topic_memory=topic_memory,
        llm_fn=llm_fn,
        use_llm_critic=use_llm_critic,
        strict_stop_gate=strict_stop_gate,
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
    rubric: str = "tool_review",
    vk_format: Optional[str] = None,
    keywords: Optional[list[str]] = None,
    topic_memory: Optional[TopicMemory] = None,
    llm_fn: Optional[LLMCallable] = None,
    use_llm_critic: bool = True,
    strict_stop_gate: bool = True,
) -> dict[str, Any]:
    """Адаптация статьи из Дзена под нативный пост ВКонтакте с точной ссылкой на эту статью и Telegram."""
    clean_body = (
        dzen_content.replace("[PROMPT]", "Промпт:\n")
        .replace("[/PROMPT]", "")
        .replace("## ", "")
    )
    facts = [
        line.strip()
        for line in clean_body.splitlines()
        if len(line.strip()) >= 28 and not line.strip().startswith("[[VISUAL_")
    ][:6]
    if not facts:
        facts = [f"Материал канала «{config.BRAND_NAME}»: {dzen_title}"]

    scout_item = ScoutItem(
        title=dzen_title,
        url=dzen_url or "https://dzen.ru/neuro_hacks_ai",
        source="dzen_sync_issue",
        summary=clean_body[:500],
        full_text=clean_body[:3600],
        facts=facts,
        keywords=keywords or ["нейросети", "промпты", "практика"],
        rubric=rubric,
        language="ru",
    )
    print(f"Адаптация синхронного выпуска Дзена для ВКонтакте ({vk_format or 'auto'}): '{dzen_title}'...")
    return _generate_vk_via_core(
        scout_item,
        vk_format=vk_format,
        dzen_article_url=dzen_url,
        topic_memory=topic_memory,
        llm_fn=llm_fn,
        use_llm_critic=use_llm_critic,
        strict_stop_gate=strict_stop_gate,
        exclude_memory_channels={"dzen", "telegram"},
    )


def adapt_sync_issue_to_vk(
    issue: SyncIssue,
    *,
    vk_format: Optional[str] = None,
    topic_memory: Optional[TopicMemory] = None,
    llm_fn: Optional[LLMCallable] = None,
    use_llm_critic: bool = True,
    strict_stop_gate: bool = True,
) -> dict[str, Any]:
    """Адаптирует объект SyncIssue в нативный пост ВКонтакте."""
    return adapt_dzen_article_to_vk(
        issue.title,
        issue.content or issue.summary,
        dzen_url=issue.dzen_url,
        rubric=issue.rubric,
        vk_format=vk_format,
        keywords=issue.keywords or issue.tags,
        topic_memory=topic_memory,
        llm_fn=llm_fn,
        use_llm_critic=use_llm_critic,
        strict_stop_gate=strict_stop_gate,
    )
