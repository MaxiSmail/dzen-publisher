import html
import re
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
from neuro_core.validator import assemble_telegram_caption, validate_draft  # noqa: E402

_TG_KNOWN_HTML_TAG_RE = re.compile(
    r"</?(?:b|strong|i|em|u|s|del|code|pre|a|tg-spoiler|blockquote|br|hr|p|div|span|ul|ol|li|h[1-6])\b[^>]*>",
    re.IGNORECASE,
)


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


def draft_to_telegram_dict(draft: EditorialDraft) -> dict[str, Any]:
    max_len = config.TEXT_MAX_LEN if draft.post_format == "text" else config.CAPTION_MAX_LEN
    cta = config.build_synced_cta(draft.dzen_article_url)
    source_url = "" if draft.dzen_article_url else draft.source_url
    caption = draft.assembled_text or assemble_telegram_caption(
        draft.body,
        source_url=source_url,
        cta_html=cta,
        max_len=max_len,
    )
    return {
        "title": draft.title,
        "formatted_text": caption,
        "post_format": draft.post_format,
        "dzen_article_url": draft.dzen_article_url,
        "image_prompt": draft.image_prompt,
        "tags": draft.tags or ["промпты", "нейросети", "практика"],
        "visuals": [v.model_dump(mode="json") for v in draft.visuals],
        "source_url": draft.source_url,
        "rubric": draft.rubric,
        "topic_key": draft.topic_key,
        "keywords": draft.keywords,
        "model_used": draft.model_used,
    }


def _fit_telegram_caption_safely(
    title: str,
    body_html: str,
    *,
    source_url: str,
    cta_html: str,
    max_len: int,
) -> str:
    """Безопасно ужимает подпись в лимит <= max_len с экранированием HTML, без дубля заголовка и без поломки CTA."""
    probe = assemble_telegram_caption("X", source_url=source_url, cta_html=cta_html, max_len=max_len)
    overhead = len(probe) - 1

    plain_body = html.unescape(_TG_KNOWN_HTML_TAG_RE.sub(" ", body_html or ""))
    plain_body = " ".join(plain_body.split())
    clean_title = " ".join((title or "").split())

    if clean_title and plain_body.lower().startswith(clean_title.lower()):
        plain_body = plain_body[len(clean_title) :].lstrip(" .,:;—-\n")

    def _clip_words(text: str, limit: int) -> str:
        if limit <= 0 or not text:
            return ""
        if len(text) <= limit:
            return text
        cut = text[:limit]
        if " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        return cut.rstrip(" .,:;—-")

    title_budget = max(max_len - overhead - 80, 20)
    trimmed_title = _clip_words(clean_title, title_budget) if clean_title else ""
    header = f"<b>{html.escape(trimmed_title)}</b>\n\n" if trimmed_title else ""
    while header and len(header) + overhead > max_len and trimmed_title:
        trimmed_title = _clip_words(trimmed_title, max(len(trimmed_title) - 12, 0))
        header = f"<b>{html.escape(trimmed_title)}</b>\n\n" if trimmed_title else ""

    raw_budget = max(max_len - overhead - len(header), 0)
    candidate_plain = _clip_words(plain_body, raw_budget)

    while True:
        body_part = f"{header}{html.escape(candidate_plain)}".strip() if candidate_plain else header.strip()
        assembled = assemble_telegram_caption(
            body_part or f"<b>{config.BRAND_NAME}</b>",
            source_url=source_url,
            cta_html=cta_html,
            max_len=max_len,
        )
        if len(assembled) <= max_len:
            return assembled
        if not candidate_plain:
            if header:
                header = ""
                continue
            return assembled[:max_len]
        next_limit = max(len(candidate_plain) - 24, 0)
        candidate_plain = _clip_words(candidate_plain, next_limit)


def generate_post_from_article(
    article_data: dict[str, Any],
    *,
    post_format: Optional[str] = None,
    dzen_article_url: str = "",
    topic_memory: Optional[TopicMemory] = None,
    llm_fn: Optional[LLMCallable] = None,
    use_llm_critic: bool = True,
    strict_stop_gate: bool = True,
    exclude_memory_channels: Optional[Iterable[str]] = None,
) -> dict[str, Any]:
    """
    Генерирует живой пост для Telegram через neuro_core («НейроСети 2027»):
    - Поддерживает чередование форматов: 'photo' (sendPhoto <= 1024) и 'text' (развёрнутый разбор/шпаргалка <= 3800).
    - При strict_stop_gate=True отменяет публикацию (EditorialError) вместо выхода слабого текста.
    """
    if not llm_fn and not config.GEMINI_API_KEY and not (config.CF_ACCOUNT_ID and config.CF_API_TOKEN):
        raise ValueError("Не заданы ключи GEMINI_API_KEY / Cloudflare Workers AI в .env!")

    scout_item = _article_to_scout_item(article_data)
    memory = topic_memory or TopicMemory(config.TOPIC_MEMORY_FILE)
    pipeline = EditorialPipeline(topic_memory=memory, llm_fn=llm_fn)

    print(f"Запрос к авторской редакции Telegram ({post_format or 'auto'}): '{scout_item.title}'...")
    draft = pipeline.generate(
        scout_item,
        ChannelType.TELEGRAM,
        post_format=post_format,
        dzen_article_url=dzen_article_url,
        use_llm_critic=use_llm_critic,
        strict_length=True,
        raise_on_failure=strict_stop_gate,
        exclude_memory_channels=exclude_memory_channels,
    )

    max_len = config.TEXT_MAX_LEN if draft.post_format == "text" else config.CAPTION_MAX_LEN
    cta = config.build_synced_cta(dzen_article_url)
    source_for_caption = "" if dzen_article_url.strip() else scout_item.url
    final_caption = assemble_telegram_caption(
        draft.body,
        source_url=source_for_caption,
        cta_html=cta,
        max_len=max_len,
    )
    draft = draft.model_copy(update={"assembled_text": final_caption})
    check = validate_draft(draft, strict_length=False, sanitize=True)

    if len(final_caption) > max_len or any(
        v.startswith(("telegram_caption_too_long", "unclosed_tag", "mismatched_closing_tag", "unmatched_closing_tag"))
        for v in check.violations
    ):
        final_caption = _fit_telegram_caption_safely(
            draft.title,
            draft.body,
            source_url=source_for_caption,
            cta_html=cta,
            max_len=max_len,
        )
        draft = draft.model_copy(update={"assembled_text": final_caption})

    print(f"Пост для Telegram готов (формат={draft.post_format}, модель={draft.model_used})!")
    return draft_to_telegram_dict(draft)


def generate_post_from_sync_issue(
    issue: SyncIssue,
    *,
    post_format: Optional[str] = None,
    topic_memory: Optional[TopicMemory] = None,
    llm_fn: Optional[LLMCallable] = None,
    use_llm_critic: bool = True,
    strict_stop_gate: bool = True,
) -> dict[str, Any]:
    """Адаптирует свежий синхронный выпуск Дзена в личную выжимку + промпт для Telegram с точной ссылкой на статью."""
    clean_content = (
        issue.content.replace("[PROMPT]", "Промпт:\n")
        .replace("[/PROMPT]", "")
        .replace("## ", "")
    )
    facts = list(issue.takeaways)
    if issue.ready_prompt:
        facts.append(f"Готовый промпт из статьи: {issue.ready_prompt}")
    if not facts:
        facts = [issue.summary or issue.title]

    article_payload = {
        "title": issue.title,
        "link": issue.source_url or issue.dzen_url,
        "content": issue.summary or clean_content[:500],
        "full_text": clean_content[:3600],
        "source": "dzen_sync_issue",
        "facts": facts,
        "keywords": issue.keywords or issue.tags,
        "rubric": issue.rubric,
    }
    return generate_post_from_article(
        article_payload,
        post_format=post_format,
        dzen_article_url=issue.dzen_url,
        topic_memory=topic_memory,
        llm_fn=llm_fn,
        use_llm_critic=use_llm_critic,
        strict_stop_gate=strict_stop_gate,
        exclude_memory_channels={"dzen", "vk"},
    )
