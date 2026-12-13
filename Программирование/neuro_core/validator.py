"""Deterministic R1/R5 content, formatting, and prompt safety guards."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from typing import Iterable

from neuro_core.config_shared import (
    BANNED_HYPE_PHRASES,
    BANNED_PROMPT_TOKENS,
    BRAND_NAME,
    COMMENT_BAIT_PHRASES,
    DZEN_HANDLE,
    TELEGRAM_CAPTION_MAX_LEN,
    TELEGRAM_CHANNEL,
    VK_HANDLE,
)
from neuro_core.models import ChannelType, EditorialDraft, ValidationResult

_MD_LINK_RE = re.compile(r"\[((?:[^\[\]]|\[[^\]]*\])+)\]\((https?://[^)\s]+)\)")
_HTML_TAG_RE = re.compile(r"</?(?:b|strong|i|em|u|s|code|pre|a|tg-spoiler|blockquote)\b[^>]*>", re.IGNORECASE)
_KNOWN_HTML_TAG_RE = re.compile(
    r"</?(?:b|strong|i|em|u|s|del|code|pre|a|tg-spoiler|blockquote|br|hr|p|div|span|ul|ol|li|h[1-6])\b[^>]*>",
    re.IGNORECASE,
)
_STALE_YEAR_RE = re.compile(r"(?<!\d)(2024|2025)(?!\d)")
_URL_RE = re.compile(r"https?://\S+")

_CTA_LINE_PREFIXES = ("⚡", "🔗", "🎁")
_CTA_HANDLES_AND_MARKERS = (
    BRAND_NAME.lower(),
    TELEGRAM_CHANNEL.lower(),
    VK_HANDLE.lower(),
    DZEN_HANDLE.lower(),
    "источник",
    "канал:",
    "сотрудничество:",
    "материалы в боте",
    "готовые паки промптов",
    "готовые шаблоны",
    "полную библиотеку готовых промптов",
    "полную подборку готовых промптов",
)

_TELEGRAM_ALLOWED_TAGS = {"b", "strong", "i", "em", "u", "s", "code", "pre", "a", "tg-spoiler", "blockquote"}
_TELEGRAM_VOID_TAGS = {"br"}


class _TelegramHTMLValidator(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.stack: list[str] = []
        self.errors: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        if tag_l in _TELEGRAM_VOID_TAGS:
            return
        if tag_l not in _TELEGRAM_ALLOWED_TAGS:
            self.errors.append(f"unsupported_telegram_html_tag:<{tag_l}>")
        self.stack.append(tag_l)

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if not self.stack:
            self.errors.append(f"unmatched_closing_tag:</{tag_l}>")
            return
        if self.stack[-1] != tag_l:
            self.errors.append(f"mismatched_closing_tag:expected </{self.stack[-1]}> got </{tag_l}>")
            if tag_l in self.stack:
                while self.stack and self.stack[-1] != tag_l:
                    self.stack.pop()
                if self.stack:
                    self.stack.pop()
        else:
            self.stack.pop()

    def close(self) -> None:
        super().close()
        for unclosed in reversed(self.stack):
            self.errors.append(f"unclosed_tag:<{unclosed}>")


def sanitize_dzen_markdown_links(text: str) -> str:
    """Convert raw Markdown links [label](url) to clean plain text for Dzen editor."""

    def _replace(match: re.Match[str]) -> str:
        label = match.group(1).strip()
        url = match.group(2).strip()
        if not label or label == url:
            return url
        return f"{label}: {url}"

    return _MD_LINK_RE.sub(_replace, text or "")


def _is_trailing_cta_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped or "?" in stripped:
        return False
    if stripped.startswith(_CTA_LINE_PREFIXES):
        return True
    lower = stripped.lower()
    # Strip lines that consist primarily of brand handles/CTA boilerplate without body prose
    if any(marker in lower for marker in _CTA_HANDLES_AND_MARKERS):
        # If it has no sentence-ending period/exclamation or is just a short CTA line, treat as CTA tail
        if len(stripped) <= 140:
            return True
    return False


def _strip_hashtags_and_tags(text: str) -> str:
    cleaned = _KNOWN_HTML_TAG_RE.sub(" ", text or "")
    cleaned = _URL_RE.sub(" ", cleaned)
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    while lines:
        last = lines[-1]
        if all(tok.startswith("#") for tok in last.split()):
            lines.pop()
            continue
        if _is_trailing_cta_line(last):
            lines.pop()
            continue
        break
    return "\n".join(lines).strip()


def check_no_closing_question(text: str) -> list[str]:
    """Ensure the post does NOT end with a reader question or comment-bait phrase."""
    violations: list[str] = []
    cleaned = _strip_hashtags_and_tags(text)
    if not cleaned:
        return violations

    lower_tail = cleaned[-500:].lower()
    for phrase in COMMENT_BAIT_PHRASES:
        if phrase in lower_tail:
            violations.append(f"comment_bait_phrase_detected:{phrase}")

    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    closing_block = "\n".join(lines[-3:]) if lines else ""
    # Strip trailing emojis/quotes/non-word symbols after punctuation while preserving .!?
    closing_block = re.sub(r"[^\wа-яА-ЯёЁ.!?]+$", "", closing_block).strip()
    raw_sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", closing_block) if s.strip()]
    sentences = [s for s in raw_sentences if re.search(r"[A-Za-zА-Яа-яЁё0-9]", s)]
    closing_sentences = sentences[-2:] if sentences else ([closing_block] if closing_block else [])
    if any("?" in sent for sent in closing_sentences):
        violations.append("closing_question_detected")

    return violations


def check_telegram_html_budget(html_text: str, max_len: int = TELEGRAM_CAPTION_MAX_LEN) -> list[str]:
    """Validate final assembled Telegram caption length and balanced HTML tags."""
    violations: list[str] = []
    text = html_text or ""
    if len(text) > max_len:
        violations.append(f"telegram_caption_too_long:{len(text)}>{max_len}")
    parser = _TelegramHTMLValidator()
    parser.feed(text)
    parser.close()
    violations.extend(parser.errors)
    return violations


def _trim_plain_text_for_html(plain_text: str, budget: int) -> str:
    """Trim plain text at a sentence or word boundary and HTML-escape safely within budget."""
    if budget <= 0:
        return ""
    text = re.sub(r"\s+", " ", (plain_text or "")).strip()
    if not text:
        return ""

    # Try full text escaped first
    escaped_full = html.escape(text, quote=False)
    if len(escaped_full) <= budget:
        return escaped_full

    # Binary search longest prefix whose escaped form + '...' fits budget
    suffix = "..." if budget > 3 else ""
    target_escaped_budget = budget - len(suffix)
    lo, hi = 0, len(text)
    best = 0
    while lo <= hi:
        mid = (lo + hi) // 2
        candidate = text[:mid].rstrip()
        if len(html.escape(candidate, quote=False)) <= target_escaped_budget:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1

    cut = text[:best].rstrip()
    # Snap back to sentence or word boundary if we didn't capture the whole string
    if best < len(text) and cut:
        sent_pos = max(cut.rfind(". "), cut.rfind("! "))
        if sent_pos >= int(len(cut) * 0.55):
            cut = cut[: sent_pos + 1].rstrip()
        elif " " in cut and text[best:best + 1] not in ("", " "):
            cut = cut.rsplit(" ", 1)[0].rstrip(" ,;:-")

    return f"{html.escape(cut, quote=False)}{suffix}" if cut else ""


def assemble_telegram_caption(
    body_html: str,
    source_url: str | None = None,
    cta_html: str | None = None,
    max_len: int = TELEGRAM_CAPTION_MAX_LEN,
) -> str:
    """Assemble final Telegram photo caption strictly <= max_len with balanced HTML."""
    clean_body = (body_html or "").strip()
    tail_parts: list[str] = []
    if source_url and source_url.strip() and source_url.strip() not in clean_body:
        tail_parts.append(f'🔗 <a href="{html.escape(source_url.strip(), quote=True)}">Источник</a>')
    if cta_html and cta_html.strip():
        tail_parts.append(cta_html.strip())

    tail = "\n\n".join(tail_parts)
    parts = [p for p in (clean_body, tail) if p]
    assembled = "\n\n".join(parts)
    if len(assembled) <= max_len and check_telegram_html_budget(assembled, max_len=max_len) == []:
        return assembled

    sep_len = 2 if (clean_body and tail) else 0
    body_budget = max_len - len(tail) - sep_len

    # If tail itself exceeds max_len, drop source link first or trim tail safely
    if body_budget < 40 and len(tail_parts) > 1:
        tail = tail_parts[-1]
        sep_len = 2 if (clean_body and tail) else 0
        body_budget = max_len - len(tail) - sep_len

    if body_budget <= 0:
        plain_all = html.unescape(_KNOWN_HTML_TAG_RE.sub(" ", assembled))
        return _trim_plain_text_for_html(plain_all, max_len)

    # First try keeping whole balanced HTML paragraphs from clean_body
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", clean_body) if p.strip()]
    kept: list[str] = []
    for para in paragraphs:
        candidate = "\n\n".join([*kept, para])
        if len(candidate) <= body_budget and check_telegram_html_budget(candidate, max_len=body_budget) == []:
            kept.append(para)
        else:
            break

    if kept:
        trimmed_body = "\n\n".join(kept)
        # If there are remaining paragraphs and substantial budget left, trim the next paragraph safely
        if len(kept) < len(paragraphs):
            rem_budget = body_budget - len(trimmed_body) - 2
            if rem_budget >= 80:
                next_plain = html.unescape(_KNOWN_HTML_TAG_RE.sub(" ", "\n\n".join(paragraphs[len(kept) :])))
                next_trimmed = _trim_plain_text_for_html(next_plain, rem_budget)
                if next_trimmed:
                    trimmed_body = f"{trimmed_body}\n\n{next_trimmed}"
    else:
        plain_body = html.unescape(_KNOWN_HTML_TAG_RE.sub(" ", clean_body))
        trimmed_body = _trim_plain_text_for_html(plain_body, body_budget)

    result = "\n\n".join(p for p in (trimmed_body, tail) if p)
    if len(result) > max_len or check_telegram_html_budget(result, max_len=max_len) != []:
        plain_body = html.unescape(_KNOWN_HTML_TAG_RE.sub(" ", clean_body))
        safe_body = _trim_plain_text_for_html(plain_body, max(body_budget, 0))
        result = "\n\n".join(p for p in (safe_body, tail) if p)
    return result[:max_len] if len(result) > max_len else result


def check_vk_formatting(text: str) -> list[str]:
    """Validate VK plain-text rules: no HTML tags, no >>> prefixes, no CAPS abuse."""
    violations: list[str] = []
    content = text or ""

    if _HTML_TAG_RE.search(content):
        violations.append("vk_html_tags_forbidden")

    for line in content.splitlines():
        if line.lstrip().startswith(">>>"):
            violations.append("vk_triple_chevron_prefix_forbidden")
            break

    # Check uppercase word ratio across alphabetic words of length >= 3 (excluding URLs & hashtags)
    text_no_urls = _URL_RE.sub(" ", content)
    words = re.findall(r"[A-Za-zА-Яа-яЁё]{3,}", text_no_urls)
    if len(words) >= 6:
        upper_words = [
            w for w in words
            if w.isupper() and w not in {"GPT", "LLM", "API", "RAG", "CLI", "MCP", "TTS", "PDF", "SQL", "IDE", "JSON", "HTML", "CSS", "RSS", "SDK"}
        ]
        ratio = len(upper_words) / len(words)
        if ratio >= 0.25:
            violations.append(f"vk_caps_abuse_ratio:{ratio:.2f}")

    return violations


def check_image_prompt_safety(prompt: str) -> list[str]:
    """Validate that positive image prompts do not contain banned tokens or Avoid: clauses."""
    violations: list[str] = []
    lower = (prompt or "").lower()
    for token in BANNED_PROMPT_TOKENS:
        if token in lower:
            violations.append(f"banned_prompt_token:{token}")
    return violations


def check_stale_years(text: str) -> list[str]:
    """Flag stale 2024/2025 year references outside URLs."""
    text_no_urls = _URL_RE.sub(" ", text or "")
    matches = sorted(set(_STALE_YEAR_RE.findall(text_no_urls)))
    if matches:
        return [f"stale_year_reference:{','.join(matches)}"]
    return []


def check_hype_cliches(text: str) -> list[str]:
    lower = (text or "").lower()
    return [f"banned_hype_cliche:{p}" for p in BANNED_HYPE_PHRASES if p in lower]


def validate_draft(
    draft: EditorialDraft,
    *,
    strict_length: bool = True,
    sanitize: bool = True,
) -> ValidationResult:
    """Run all deterministic channel & compliance checks on an EditorialDraft."""
    violations: list[str] = []
    text = draft.assembled_text or draft.body

    if sanitize and draft.channel == ChannelType.DZEN:
        text = sanitize_dzen_markdown_links(text)

    if not (draft.title or "").strip():
        violations.append("missing_title")

    # Shared content invariants (check both assembled_text and draft.body so appended CTAs never mask closing questions)
    q_violations = check_no_closing_question(text)
    if (draft.body or "").strip() and draft.body.strip() != text.strip():
        for v in check_no_closing_question(draft.body):
            if v not in q_violations:
                q_violations.append(v)
    violations.extend(q_violations)
    violations.extend(check_stale_years(f"{draft.title}\n{text}"))
    violations.extend(check_hype_cliches(f"{draft.title}\n{text}"))

    if draft.image_prompt:
        violations.extend(check_image_prompt_safety(draft.image_prompt))
    for idx, vis in enumerate(draft.visuals):
        if vis.flux_scene:
            for v in check_image_prompt_safety(vis.flux_scene):
                violations.append(f"visual_{idx}_{v}")

    # Channel-specific invariants
    if draft.channel == ChannelType.DZEN:
        if _MD_LINK_RE.search(text):
            violations.append("dzen_markdown_links_forbidden")
        if strict_length and not (3000 <= len(text) <= 5500):
            violations.append(f"dzen_length_out_of_range:{len(text)}")
        if "## " not in text:
            violations.append("dzen_missing_h2_headings")
        if "[PROMPT]" not in text or "[/PROMPT]" not in text:
            violations.append("dzen_missing_prompt_block")
        if "[[VISUAL_1]]" not in text:
            violations.append("dzen_missing_visual_marker")
        if len(draft.visuals) < 2:
            violations.append(f"dzen_insufficient_visuals:{len(draft.visuals)}")

    elif draft.channel == ChannelType.TELEGRAM:
        violations.extend(check_telegram_html_budget(text, max_len=TELEGRAM_CAPTION_MAX_LEN))
        if strict_length and len(draft.body.strip()) < 450:
            violations.append(f"telegram_body_too_short:{len(draft.body.strip())}")

    elif draft.channel == ChannelType.VK:
        violations.extend(check_vk_formatting(text))
        if strict_length and not (1000 <= len(text) <= 1900):
            violations.append(f"vk_length_out_of_range:{len(text)}")
        if draft.poll_options and not (2 <= len(draft.poll_options) <= 4):
            violations.append(f"vk_poll_options_count:{len(draft.poll_options)}")

    return ValidationResult(
        ok=len(violations) == 0,
        violations=violations,
        sanitized_text=text,
    )
