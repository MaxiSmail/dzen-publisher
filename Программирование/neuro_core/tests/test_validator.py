"""Tests for deterministic R1/R5 validator guards."""

from __future__ import annotations

from neuro_core.models import ChannelType, EditorialDraft, VisualKind, VisualSpec
from neuro_core.validator import (
    assemble_telegram_caption,
    check_image_prompt_safety,
    check_no_closing_question,
    check_telegram_html_budget,
    check_vk_formatting,
    sanitize_dzen_markdown_links,
    validate_draft,
)


def test_no_closing_question_and_comment_bait() -> None:
    assert check_no_closing_question("Готовый вывод без вопроса.\n\n#нейросети") == []
    assert check_no_closing_question("А что вы думаете по этому поводу?\n\n#нейросети") != []
    assert check_no_closing_question("Пишите в комментариях свои кейсы.") != []
    # Trailing emoji/quotes after ?
    assert "closing_question_detected" in check_no_closing_question("Пробовали уже? 🚀")
    assert "closing_question_detected" in check_no_closing_question("Пробовали уже? »")
    # Penultimate sentence question
    assert "closing_question_detected" in check_no_closing_question(
        "Полезный разбор. Стоит ли внедрять? Итоговый вывод готов."
    )
    # Appended CTA lines must not mask a closing question in the body
    tg_assembled = (
        "<b>Разбор MCP</b>\n\nГотовы проверить в деле?\n\n"
        '🔗 <a href="https://example.com/?utm_source=tg">Источник</a>\n\n'
        '⚡ <a href="https://t.me/neuro_tech2026">НейроСети 2026</a> | 🎁 <a href="https://t.me/bot?start=1">Промпты</a>'
    )
    assert "closing_question_detected" in check_no_closing_question(tg_assembled)
    # Query param '?' inside URL without closing question must still pass
    assert (
        check_no_closing_question(
            "Итоговый вывод готов.\n\nМатериалы: https://t.me/neuro_tech2026_bot?start=prompts2026\n\n#нейросети"
        )
        == []
    )
    # validate_draft checks draft.body as well as assembled_text
    draft_with_hidden_q = EditorialDraft(
        channel=ChannelType.TELEGRAM,
        title="Скрытый вопрос",
        body="<b>Разбор</b>\n\n" + ("Практический текст для проверки бюджета. " * 14) + " Попробуете сами?",
        assembled_text=(
            "<b>Разбор</b>\n\n"
            + ("Практический текст для проверки бюджета. " * 14)
            + " Попробуете сами?\n\n⚡ НейроСети 2026"
        ),
    )
    val = validate_draft(draft_with_hidden_q, strict_length=False)
    assert not val.ok
    assert "closing_question_detected" in val.violations


def test_dzen_markdown_link_sanitization_and_validation() -> None:
    raw = "Подпишитесь на [НейроСети 2026](https://t.me/neuro_tech2026) прямо сейчас."
    sanitized = sanitize_dzen_markdown_links(raw)
    assert "[НейроСети 2026](" not in sanitized
    assert "https://t.me/neuro_tech2026" in sanitized

    nested = "Смотрите [Документация [v2]](https://example.com/docs?a=1) для деталей."
    assert sanitize_dzen_markdown_links(nested) == "Смотрите Документация [v2]: https://example.com/docs?a=1 для деталей."

    long_body = (
        "## Введение в практику\n\n"
        + ("Подробный технический разбор рабочего пайплайна автоматизации с примерами настроек и проверками. " * 38)
        + "\n\n[[VISUAL_1]]\n\n"
        "## Рабочий промпт\n\n"
        "[PROMPT]\nРоль: инженер. Выполни проверку конфигурации.\n[/PROMPT]\n\n"
        "[[VISUAL_2]]\n\n"
        "Итог: воспроизводимый процесс экономит часы работы.\n"
        "Материалы в [НейроСети 2026](https://t.me/neuro_tech2026)."
    )
    draft = EditorialDraft(
        channel=ChannelType.DZEN,
        title="Практический пайплайн 2026",
        body=long_body,
        assembled_text=long_body,
        visuals=[
            VisualSpec(kind=VisualKind.DZEN_COVER, title="Cover"),
            VisualSpec(kind=VisualKind.DZEN_DIAGRAM, title="Diagram"),
        ],
    )
    res = validate_draft(draft)
    assert res.ok, res.violations
    assert "[НейроСети 2026](" not in res.sanitized_text


def test_telegram_html_budget_and_balance() -> None:
    good = assemble_telegram_caption(
        "<b>Заголовок</b>\n\n<code>Промпт для копирования</code>\n\nЧёткий вывод без вопроса.",
        source_url="https://github.com/example/repo",
        cta_html='⚡ <a href="https://t.me/neuro_tech2026">НейроСети 2026</a>',
    )
    assert len(good) <= 1024
    assert check_telegram_html_budget(good) == []

    unclosed = "<b>Заголовок\n\n<code>код</code>"
    assert any("unclosed_tag" in v for v in check_telegram_html_budget(unclosed))

    too_long = "<b>Тест</b> " + ("а" * 1050)
    assert any("telegram_caption_too_long" in v for v in check_telegram_html_budget(too_long))

    # Oversized body with unescaped '<v2>' & '&' gets trimmed strictly <= 1024 with valid balanced HTML & intact CTA
    oversized_body = "<b>Инструмент v2</b>\n\n" + ("Подробный разбор пайплайна <v2> & автоматизации. " * 35)
    cta = '⚡ <a href="https://t.me/neuro_tech2026">НейроСети 2026</a>'
    trimmed = assemble_telegram_caption(
        oversized_body,
        source_url="https://github.com/example/repo",
        cta_html=cta,
        max_len=1024,
    )
    assert len(trimmed) <= 1024
    assert check_telegram_html_budget(trimmed, max_len=1024) == []
    assert "https://github.com/example/repo" in trimmed
    assert cta in trimmed
    assert "&lt;v2&gt;" in trimmed
    assert "&amp;" in trimmed


def test_vk_formatting_blocks_html_chevrons_and_caps() -> None:
    assert check_vk_formatting("Обычный чистый текст\n\nПромпт:\n  Сделай сводку.") == []
    assert "vk_html_tags_forbidden" in check_vk_formatting("Текст с <b>тегом</b>")
    assert "vk_triple_chevron_prefix_forbidden" in check_vk_formatting("Промпт:\n>>> Сделай план")
    caps_spam = "ЭТОТ ЗАГОЛОВОК ПОЛНОСТЬЮ НАПИСАН КАПСОМ ДЛЯ ПРОВЕРКИ СПАМА И ОШИБОК"
    assert any("vk_caps_abuse_ratio" in v for v in check_vk_formatting(caps_spam))


def test_image_prompt_safety_and_stale_years() -> None:
    bad_prompt = "Editorial desk, Avoid: robot faces, neon glow, cyberpunk, 3d render, pollinations"
    violations = check_image_prompt_safety(bad_prompt)
    assert any("avoid:" in v for v in violations)
    assert any("pollinations" in v for v in violations)
    assert any("robot" in v for v in violations)
    assert any("neon" in v for v in violations)

    good_prompt = "Minimalist Scandinavian engineering studio desk, brushed aluminum laptop, natural daylight, 35mm documentary photo"
    assert check_image_prompt_safety(good_prompt) == []

    stale_draft = EditorialDraft(
        channel=ChannelType.VK,
        title="Обзор за 2025 год",
        body="Подробный практический разбор 2025 года. " * 35,
        assembled_text="Подробный практический разбор 2025 года. " * 35,
    )
    res = validate_draft(stale_draft)
    assert any("stale_year_reference" in v for v in res.violations)
