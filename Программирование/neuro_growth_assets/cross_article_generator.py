"""Standalone cross-article Markdown generator for VC.ru and Habr.

Converts a plain article ``dict`` or a Dzen archive JSON file into clean,
publication-ready Markdown drafts for VC.ru and Habr without external
dependencies on ``neuro_core``.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_DRAFTS_DIR = SCRIPT_DIR / "drafts"

TG_CHANNEL_URL = "https://t.me/neuro_tech2026"
BOT_DEEP_LINK = "https://t.me/OtchetDzenBot?start=prompts2026"
DZEN_CHANNEL_URL = "https://dzen.ru/neuro_hacks_ai"
GITHUB_CATALOG_URL = "https://github.com/MaxiSmail/neuro-prompts-catalog"

COMMENT_BAIT_PATTERNS = (
    "пишите в комментариях",
    "делитесь в комментариях",
    "делитесь опытом",
    "делитесь мнением",
    "а что вы думаете",
    "как вам такой",
    "какой инструмент выбираете",
    "обсудим в комментариях",
    "напишите в комментариях",
)

PROMO_TAIL_MARKERS = (
    "подпишитесь на наш канал",
    "полную подборку готовых промптов",
    "заберите их в один клик",
)


def _normalize_article_payload(data: dict[str, Any]) -> dict[str, Any]:
    """Extract normalized title, content, tags, and timestamp from a dict or Dzen archive JSON."""
    if not isinstance(data, dict):
        raise ValueError("Article payload must be a JSON object / dict.")

    article = data.get("article") if isinstance(data.get("article"), dict) else data
    title = str(article.get("title") or "").strip()
    content = str(article.get("content") or article.get("body") or "").strip()
    raw_tags = article.get("tags") or []
    tags = [str(t).strip().lstrip("#") for t in raw_tags if str(t).strip()]
    timestamp = str(data.get("timestamp") or article.get("timestamp") or "").strip()

    if not title or not content:
        raise ValueError("Article payload must contain non-empty 'title' and 'content'.")

    return {
        "title": title,
        "content": content,
        "tags": tags,
        "timestamp": timestamp,
    }


def _to_sentence_case(heading: str) -> str:
    """Convert shouty ALL-CAPS headings into clean Sentence case while keeping acronyms."""
    stripped = heading.strip().lstrip("#").strip()
    letters = [ch for ch in stripped if ch.isalpha()]
    if not letters:
        return stripped
    upper_ratio = sum(1 for ch in letters if ch.isupper()) / len(letters)
    if upper_ratio <= 0.7:
        return stripped

    words = stripped.split()
    keep_upper = {"ИИ", "AI", "API", "LLM", "SDK", "CI", "CD", "JSON", "SQL", "VC", "VK", "TG"}
    normalized_words: list[str] = []
    for idx, word in enumerate(words):
        clean = word.strip(".,:;!?()«»\"'")
        if clean in keep_upper or (clean.isascii() and len(clean) <= 4 and clean.isupper()):
            normalized_words.append(word)
        elif idx == 0:
            normalized_words.append(word.capitalize())
        else:
            normalized_words.append(word.lower())
    return " ".join(normalized_words)


def _convert_prompt_blocks(text: str) -> str:
    """Replace [PROMPT]...[/PROMPT] markers with fenced Markdown code blocks."""
    pattern = re.compile(r"\[PROMPT\]\s*(.*?)\s*\[/PROMPT\]", flags=re.DOTALL | re.IGNORECASE)
    return pattern.sub(lambda m: f"```text\n{m.group(1).strip()}\n```", text)


def _strip_visual_markers(text: str) -> str:
    """Remove Dzen [[VISUAL_N]] placement tags cleanly without leaving broken markup."""
    cleaned = re.sub(r"\n?\[\[VISUAL_\d+\]\]\n?", "\n\n", text)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


_URL_RE = re.compile(r"https?://\S+", flags=re.IGNORECASE)


def _strip_urls(text: str) -> str:
    """Remove HTTP/HTTPS URLs so query parameters (?utm=...) are not treated as questions."""
    return _URL_RE.sub("", text)


def _ends_with_question(text: str) -> bool:
    """Return True if text ends with a question mark, ignoring URLs and trailing emojis/quotes/parens."""
    without_urls = _strip_urls(text).rstrip()
    if not without_urls:
        return False
    # Trim trailing whitespace, emojis, quotes, closing brackets, and non-? punctuation
    idx = len(without_urls)
    while idx > 0:
        ch = without_urls[idx - 1]
        if ch == "?":
            return True
        if ch.isalnum():
            return False
        idx -= 1
    return False


def _matches_comment_bait(text: str) -> bool:
    """Return True if text contains comment-bait phrases."""
    lower = text.strip().lower()
    return any(phrase in lower for phrase in COMMENT_BAIT_PATTERNS)


def _split_sentences_preserving_urls(paragraph: str) -> list[str]:
    """Split a paragraph into sentences without breaking inside URLs."""
    placeholders: dict[str, str] = {}

    def _stash(match: re.Match[str]) -> str:
        token = f"__URL_TOKEN_{len(placeholders)}__"
        placeholders[token] = match.group(0)
        return token

    masked = _URL_RE.sub(_stash, paragraph.strip())
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", masked) if p.strip()]
    restored: list[str] = []
    for part in parts:
        for token, original in placeholders.items():
            part = part.replace(token, original)
        restored.append(part)
    return restored


def _is_closing_question_or_bait(paragraph: str) -> bool:
    """Return True if a paragraph ends with a reader question or comment-bait CTA."""
    stripped = paragraph.strip()
    if not stripped or stripped.startswith("```") or stripped.startswith("## "):
        return False
    if _matches_comment_bait(stripped):
        return True
    if _ends_with_question(stripped):
        return True
    sentences = _split_sentences_preserving_urls(stripped)
    if len(sentences) >= 2:
        penultimate, last = sentences[-2], sentences[-1]
        if _ends_with_question(penultimate) and len(_strip_urls(last).strip()) <= 80:
            return True
    return False


def _strip_closing_questions_from_paragraph(paragraph: str) -> str:
    """Strip trailing reader questions or comment-bait sentences from the final paragraph."""
    stripped = paragraph.strip()
    if not stripped or stripped.startswith("```") or stripped.startswith("## "):
        return stripped

    if "\n" in stripped:
        lines = [ln.rstrip() for ln in stripped.splitlines() if ln.strip()]
        while lines and _is_closing_question_or_bait(lines[-1]):
            last_trimmed = _strip_closing_questions_from_paragraph(lines[-1])
            if last_trimmed:
                lines[-1] = last_trimmed
                break
            lines.pop()
        if not lines:
            return ""
        if len(lines) >= 2 and _ends_with_question(lines[-2]) and len(_strip_urls(lines[-1]).strip()) <= 80:
            penultimate_trimmed = _strip_closing_questions_from_paragraph(lines[-2])
            lines = [*lines[:-2], *([penultimate_trimmed] if penultimate_trimmed else [])]
        return "\n".join(lines).strip()

    sentences = _split_sentences_preserving_urls(stripped)
    if not sentences:
        return ""

    # If the penultimate sentence is a question followed only by a short trailing tag/emoji/remark, drop both
    if len(sentences) >= 2 and _ends_with_question(sentences[-2]) and len(_strip_urls(sentences[-1]).strip()) <= 80:
        sentences = sentences[:-2]

    while sentences and (_ends_with_question(sentences[-1]) or _matches_comment_bait(sentences[-1])):
        sentences.pop()

    return " ".join(sentences).strip()


def _clean_article_paragraphs(raw_content: str) -> tuple[str, list[str]]:
    """Normalize Dzen/editorial body into clean Markdown lead + body sections."""
    prepared = raw_content.replace("\r\n", "\n").strip()
    prepared = _convert_prompt_blocks(prepared)
    prepared = _strip_visual_markers(prepared)

    # Split outside fenced code blocks so code blocks stay intact
    blocks = re.split(r"\n\s*\n", prepared)
    cleaned_blocks: list[str] = []
    in_code_fence = False

    for block in blocks:
        stripped = block.strip()
        if not stripped:
            continue

        if stripped.startswith("```"):
            cleaned_blocks.append(stripped)
            if stripped.count("```") % 2 == 1:
                in_code_fence = not in_code_fence
            continue

        if in_code_fence:
            cleaned_blocks.append(stripped)
            if "```" in stripped:
                in_code_fence = False
            continue

        lower = stripped.lower()
        if any(marker in lower for marker in PROMO_TAIL_MARKERS):
            # Keep first sentence if it introduces genuine article context, drop Dzen CTA tail
            sentences = re.split(r"(?<=[.!])\s+", stripped)
            kept = [
                s
                for s in sentences
                if not any(m in s.lower() for m in PROMO_TAIL_MARKERS)
                and "t.me/neuro_tech2026" not in s.lower()
            ]
            if not kept:
                continue
            stripped = " ".join(kept).strip()
            if not stripped:
                continue

        # Convert bare single-line heading (Markdown ## or ALL CAPS)
        lines = stripped.splitlines()
        if len(lines) == 1 and (
            stripped.startswith("## ")
            or (len(stripped) <= 90 and stripped == stripped.upper() and any(c.isalpha() for c in stripped))
        ):
            heading_text = _to_sentence_case(stripped)
            cleaned_blocks.append(f"## {heading_text}")
            continue

        # Convert leading "> " or ">>> " prefix spam if present
        normalized_lines: list[str] = []
        for line in lines:
            if line.lstrip().startswith(">>>"):
                normalized_lines.append(line.lstrip()[3:].strip())
            else:
                normalized_lines.append(line)
        candidate = "\n".join(normalized_lines).strip()

        cleaned_blocks.append(candidate)

    # Strip trailing reader-question / comment-bait paragraphs or trailing question sentences from the end
    while cleaned_blocks and _is_closing_question_or_bait(cleaned_blocks[-1]):
        trimmed = _strip_closing_questions_from_paragraph(cleaned_blocks[-1])
        if trimmed:
            cleaned_blocks[-1] = trimmed
            break
        cleaned_blocks.pop()

    # Extract lead paragraph (first non-heading block) and remaining body
    lead = ""
    body_blocks: list[str] = []
    for idx, block in enumerate(cleaned_blocks):
        if not lead and not block.startswith("## ") and not block.startswith("```"):
            lead = block
            body_blocks = cleaned_blocks[idx + 1 :]
            break
    else:
        body_blocks = cleaned_blocks

    # Ensure zero trailing '?' anywhere at the end of body_blocks
    while body_blocks and _is_closing_question_or_bait(body_blocks[-1]):
        trimmed = _strip_closing_questions_from_paragraph(body_blocks[-1])
        if trimmed:
            body_blocks[-1] = trimmed
            break
        body_blocks.pop()

    return lead, body_blocks


def _format_tags(tags: list[str], default_tags: list[str], limit: int = 6) -> list[str]:
    """Merge and deduplicate tags cleanly."""
    seen: set[str] = set()
    result: list[str] = []
    for tag in [*tags, *default_tags]:
        clean = tag.replace("_", " ").strip()
        key = clean.lower()
        if clean and key not in seen:
            seen.add(key)
            result.append(clean)
        if len(result) >= limit:
            break
    return result


def build_vc_draft(article_data: dict[str, Any]) -> str:
    """Format an article dictionary or Dzen archive payload as a clean VC.ru Markdown draft."""
    norm = _normalize_article_payload(article_data)
    lead, body_blocks = _clean_article_paragraphs(norm["content"])
    vc_tags = _format_tags(
        norm["tags"],
        ["ИИ", "Автоматизация", "Нейросети", "Промпты", "Кейсы"],
        limit=5,
    )

    lines: list[str] = [
        f"# {norm['title']}",
        "",
        f"> Площадка: VC.ru · Рубрика: ИИ и автоматизация · Теги: {', '.join(vc_tags)}",
        "",
    ]
    if lead:
        lines.extend([lead, ""])

    for block in body_blocks:
        lines.extend([block, ""])

    lines.extend(
        [
            "---",
            "",
            "## Материалы и шаблоны к статье",
            "",
            f"- Открытый каталог промптов и схем: {GITHUB_CATALOG_URL}",
            f"- Бот выдачи 4 промпт-паков в Telegram: [@OtchetDzenBot]({BOT_DEEP_LINK})",
            f"- Практические разборы инструментов в Telegram: [@neuro_tech2026]({TG_CHANNEL_URL})",
            f"- Полная серия технических гайдов в Дзене: [НейроСети 2026]({DZEN_CHANNEL_URL})",
            "",
        ]
    )
    return "\n".join(lines).strip() + "\n"


def build_habr_draft(article_data: dict[str, Any]) -> str:
    """Format an article dictionary or Dzen archive payload as a clean Habr Markdown draft."""
    norm = _normalize_article_payload(article_data)
    lead, body_blocks = _clean_article_paragraphs(norm["content"])
    habr_tags = _format_tags(
        norm["tags"],
        ["Искусственный интеллект", "Автоматизация", "Python", "Промпт-инжиниринг", "LLM"],
        limit=6,
    )
    hubs = [
        "Искусственный интеллект",
        "Машинное обучение",
        "Разработка систем автоматизации",
        "Python",
    ]

    lines: list[str] = [
        f"# {norm['title']}",
        "",
        "<!-- Параметры публикации на Хабре -->",
        f"- **Хабы:** {', '.join(hubs)}",
        f"- **Теги:** {', '.join(habr_tags)}",
        "- **Сложность:** Средний · **Тип:** Практический разбор / Кейс",
        "",
    ]

    if lead:
        lines.extend([lead, "", "<cut />", ""])
    else:
        lines.extend(["<cut />", ""])

    for block in body_blocks:
        lines.extend([block, ""])

    lines.extend(
        [
            "---",
            "",
            "## Полезные ссылки",
            "",
            f"- Репозиторий с воспроизводимыми промпт-шаблонами: [MaxiSmail/neuro-prompts-catalog]({GITHUB_CATALOG_URL})",
            f"- Автоматическая выдача промпт-паков в Telegram: [@OtchetDzenBot]({BOT_DEEP_LINK})",
            f"- Технические заметки и разборы новых моделей: [@neuro_tech2026]({TG_CHANNEL_URL})",
            f"- Расширенные разборы архитектур и пайплайнов: [dzen.ru/neuro_hacks_ai]({DZEN_CHANNEL_URL})",
            "",
        ]
    )
    return "\n".join(lines).strip() + "\n"


def generate_cross_articles(
    article_data: dict[str, Any],
    output_dir: Path | str | None = None,
    platforms: tuple[str, ...] = ("vc", "habr"),
    prefix: str = "sample_article",
) -> dict[str, Path]:
    """Generate Markdown drafts for requested platforms and write them to ``output_dir``."""
    target_dir = Path(output_dir) if output_dir else DEFAULT_DRAFTS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    outputs: dict[str, Path] = {}
    if "vc" in platforms:
        vc_path = target_dir / f"vc_{prefix}.md"
        vc_path.write_text(build_vc_draft(article_data), encoding="utf-8")
        outputs["vc"] = vc_path
    if "habr" in platforms:
        habr_path = target_dir / f"habr_{prefix}.md"
        habr_path.write_text(build_habr_draft(article_data), encoding="utf-8")
        outputs["habr"] = habr_path
    return outputs


SAMPLE_ARTICLE_DICT: dict[str, Any] = {
    "timestamp": "2026-12-13T17:00:00Z",
    "article": {
        "title": "Гибридный ИИ-пайплайн на Python и Cloudflare Workers: экономия 80% токенов в автопостинге",
        "content": (
            "Большинство команд в 2026 году пытаются решать всю цепочку контента и автоматизации одним большим промптом к дорогой модели. "
            "На практике это приводит к трём проблемам: росту задержек, плавающему формату ответа и лишним расходам на токены там, где хватает детерминированного кода.\n\n"
            "## Архитектура разделения задач\n\n"
            "Рабочая схема строится на жёстком разделении этапов: парсинг и дедупликацию выполняет обычный код, а Pro-модель подключается только на этапе синтеза и редактуры.\n\n"
            "[[VISUAL_1]]\n\n"
            "1. Скаут собирает свежие релизы через RSS, GitHub Search API и Algolia HN и отсекает повторы по локальной памяти тем.\n"
            "2. Редактор получает уже проверенный пакет фактов и формирует структуру с примерами команд и конфигов.\n"
            "3. Детерминированный валидатор проверяет длину текста, баланс HTML-тегов и отсутствие выдуманных ссылок до публикации.\n\n"
            "## Шаблон системного промпта для строгого фактчекинга\n\n"
            "[PROMPT]\n"
            "Роль: технический редактор и фактчекер.\n"
            "Опора: используй только факты из блока <facts>.\n"
            "Запрет: не добавляй выдуманные бенчмарки, несуществующие параметры CLI и финальные вопросы читателю.\n"
            "Выход: структурированный разбор с шагами проверки и блоком кода.\n"
            "[/PROMPT]\n\n"
            "[[VISUAL_2]]\n\n"
            "## Результат внедрения\n\n"
            "Вынос валидации и маршрутизации в код сократил число повторных вызовов LLM и убрал тихие падения при публикации. "
            "Отдельный Cloudflare Worker обрабатывает выдачу материалов подписчикам без аренды отдельного сервера.\n\n"
            "А вы уже пробовали разделять этапы пайплайна? Пишите в комментариях!"
        ),
        "tags": ["искусственный_интеллект", "python", "cloudflare_workers", "автоматизация", "промпты"],
    },
}


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for generating VC.ru and Habr Markdown drafts."""
    parser = argparse.ArgumentParser(
        description="Convert a Dzen article JSON or sample dict into VC.ru & Habr Markdown drafts.",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Path to Dzen archive JSON or plain article JSON file. Uses built-in sample if omitted.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_DRAFTS_DIR,
        help="Directory where generated Markdown drafts will be saved.",
    )
    parser.add_argument(
        "--platforms",
        nargs="+",
        choices=["vc", "habr"],
        default=["vc", "habr"],
        help="Target platforms to generate drafts for.",
    )
    parser.add_argument(
        "--prefix",
        default="sample_article",
        help="Output filename prefix (creates vc_<prefix>.md / habr_<prefix>.md).",
    )

    args = parser.parse_args(argv)
    if args.input is not None:
        raw_text = args.input.read_text(encoding="utf-8")
        payload = json.loads(raw_text)
    else:
        payload = SAMPLE_ARTICLE_DICT

    generated = generate_cross_articles(
        payload,
        output_dir=args.output_dir,
        platforms=tuple(args.platforms),
        prefix=args.prefix,
    )
    for platform, out_path in generated.items():
        print(f"[{platform.upper()}] Generated: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
