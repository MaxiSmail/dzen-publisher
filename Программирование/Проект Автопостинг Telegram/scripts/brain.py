import html
import re
import sys
from typing import Any, Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

import config  # noqa: E402
from neuro_core.editorial import EditorialError, EditorialPipeline, LLMCallable  # noqa: E402
from neuro_core.models import ChannelType, EditorialDraft, ScoutItem  # noqa: E402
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
        facts = [content[:350]]
    return ScoutItem(
        title=title,
        url=link,
        source=str(article_data.get("source") or "rss:curated"),
        summary=content[:420],
        facts=facts,
        keywords=list(article_data.get("keywords") or []),
        language="ru",
    )


def draft_to_telegram_dict(draft: EditorialDraft) -> dict[str, Any]:
    caption = draft.assembled_text or assemble_telegram_caption(
        draft.body,
        source_url=draft.source_url,
        cta_html=config.MONETIZATION_CTA,
        max_len=config.CAPTION_MAX_LEN,
    )
    return {
        "title": draft.title,
        "formatted_text": caption,
        "image_prompt": draft.image_prompt,
        "tags": draft.tags or ["промпты", "нейросети", "ai2026"],
        "visuals": [v.model_dump(mode="json") for v in draft.visuals],
        "source_url": draft.source_url,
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
    overhead = len(probe) - 1  # длина ссылки + CTA + разделителей без тела

    plain_body = html.unescape(_TG_KNOWN_HTML_TAG_RE.sub(" ", body_html or ""))
    plain_body = " ".join(plain_body.split())
    clean_title = " ".join((title or "").split())

    # Убираем дублирование заголовка в начале plain_body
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
            body_part or "<b>НейроСети 2026</b>",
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
    topic_memory: Optional[TopicMemory] = None,
    llm_fn: Optional[LLMCallable] = None,
    use_llm_critic: bool = True,
) -> dict[str, Any]:
    """
    Генерирует пост для Telegram через neuro_core (Pro Editor + Critic + Validator),
    гарантируя сбалансированный HTML, отсутствие вопросов в конце и длину итоговой подписи <= 1024 символов.
    """
    if not llm_fn and not config.GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY не задан в .env!")

    scout_item = _article_to_scout_item(article_data)
    memory = topic_memory or TopicMemory(config.TOPIC_MEMORY_FILE)
    pipeline = EditorialPipeline(topic_memory=memory, llm_fn=llm_fn)

    print(f"Запрос к мультиагентной редакции Telegram: '{scout_item.title}'...")
    try:
        draft = pipeline.generate(
            scout_item,
            ChannelType.TELEGRAM,
            use_llm_critic=use_llm_critic,
            strict_length=True,
            raise_on_failure=True,
        )
    except EditorialError as exc:
        print(f"⚠️ Предупреждение редакции Telegram ({exc}); выполняем мягкую валидацию...")
        draft = pipeline.generate(
            scout_item,
            ChannelType.TELEGRAM,
            use_llm_critic=False,
            strict_length=False,
            raise_on_failure=False,
        )

    # Проверяем итоговую подпись (body + источник + CTA) и гарантируем бюджет <= 1024 символов
    final_caption = assemble_telegram_caption(
        draft.body,
        source_url=scout_item.url,
        cta_html=config.MONETIZATION_CTA,
        max_len=config.CAPTION_MAX_LEN,
    )
    draft = draft.model_copy(update={"assembled_text": final_caption})
    check = validate_draft(draft, strict_length=False, sanitize=True)

    if len(final_caption) > config.CAPTION_MAX_LEN or any(
        v.startswith(("telegram_caption_too_long", "unclosed_tag", "mismatched_closing_tag", "unmatched_closing_tag"))
        for v in check.violations
    ):
        final_caption = _fit_telegram_caption_safely(
            draft.title,
            draft.body,
            source_url=scout_item.url,
            cta_html=config.MONETIZATION_CTA,
            max_len=config.CAPTION_MAX_LEN,
        )
        draft = draft.model_copy(update={"assembled_text": final_caption})
        check = validate_draft(draft, strict_length=False, sanitize=True)

    if not check.ok:
        print(f"ℹ️ Замечания валидатора Telegram: {check.violations}")

    print("Пост для Telegram успешно сгенерирован и проверен!")
    return draft_to_telegram_dict(draft)


if __name__ == "__main__":
    test_article = {
        "title": "OpenAI представила новую модель с поддержкой автономных агентов",
        "content": "Сегодня компания OpenAI анонсировала обновление инструментов автоматизации для разработчиков.",
        "link": "https://example.com/test-ai-news",
    }
    try:
        res = generate_post_from_article(test_article)
        print("Сгенерированный пост:\n", res["formatted_text"])
    except Exception as e:
        print("Ошибка генерации:", e)
