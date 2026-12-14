"""Multi-agent Pro Editor + Critic & Fact-Checker pipeline for «НейроСети 2026»."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable, Iterable

from neuro_core.config_shared import (
    BRAND_NAME,
    TELEGRAM_CHANNEL,
    TELEGRAM_LEAD_BOT_URL,
    TELEGRAM_URL,
    get_editorial_model_cascade,
    get_env,
)
from neuro_core.models import (
    ChannelType,
    EditorialDraft,
    ScoutItem,
    ThemeMode,
    VisualKind,
    VisualSpec,
)
from neuro_core.topic_memory import TopicMemory, compute_topic_key
from neuro_core.validator import (
    assemble_telegram_caption,
    sanitize_dzen_markdown_links,
    validate_draft,
)

logger = logging.getLogger(__name__)

LLMCallable = Callable[[str, str, str], str]


class EditorialError(RuntimeError):
    """Raised when editorial generation fails Critic/Validator after max revisions."""


def _strip_json_fences(raw: str) -> str:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _parse_json_payload(raw: str) -> dict[str, Any]:
    cleaned = _strip_json_fences(raw)
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if match:
        data = json.loads(match.group(0))
        if isinstance(data, dict):
            return data
    raise ValueError(f"Unable to parse JSON from LLM output: {cleaned[:200]}")


def _default_gemini_call(model: str, system_prompt: str, user_prompt: str) -> str:
    api_key = get_env("GEMINI_API_KEY")
    if not api_key:
        raise EditorialError("GEMINI_API_KEY is not configured")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model,
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            response_mime_type="application/json",
            temperature=0.55,
        ),
    )
    return response.text or "{}"


def _is_retryable_model_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(code in msg for code in ("404", "429", "503", "resource_exhausted", "not found", "unavailable", "quota"))


def call_with_model_cascade(
    system_prompt: str,
    user_prompt: str,
    *,
    llm_fn: LLMCallable | None = None,
    models: list[str] | None = None,
) -> tuple[str, str]:
    """Call LLM across configured model cascade, falling back on 404/429/503."""
    caller = llm_fn or _default_gemini_call
    cascade = models or get_editorial_model_cascade()
    last_exc: Exception | None = None
    for model in cascade:
        try:
            raw = caller(model, system_prompt, user_prompt)
            return raw, model
        except Exception as exc:
            last_exc = exc
            logger.warning("Editorial model %s failed: %s", model, exc)
            if not _is_retryable_model_error(exc) and llm_fn is not None:
                raise
    raise EditorialError(f"All editorial models failed: {last_exc}")


def parse_dzen_blocks(content: str) -> list[dict[str, Any]]:
    """Parse Dzen article content into structured blocks for publisher.py without raw markup."""
    blocks: list[dict[str, Any]] = []
    lines = (content or "").splitlines()
    idx = 0
    while idx < len(lines):
        line = lines[idx].strip()
        if not line:
            idx += 1
            continue

        visual_match = re.fullmatch(r"\[\[VISUAL_(\d+)\]\]", line)
        if visual_match:
            blocks.append({"type": "visual", "index": int(visual_match.group(1))})
            idx += 1
            continue

        if line.startswith("[PROMPT]"):
            prompt_lines: list[str] = []
            first_rest = line[len("[PROMPT]") :].strip()
            if first_rest:
                if "[/PROMPT]" in first_rest:
                    prompt_lines.append(first_rest.replace("[/PROMPT]", "").strip())
                    blocks.append({"type": "prompt", "text": "\n".join(prompt_lines).strip()})
                    idx += 1
                    continue
                prompt_lines.append(first_rest)
            idx += 1
            while idx < len(lines):
                cur = lines[idx]
                if "[/PROMPT]" in cur:
                    tail = cur.split("[/PROMPT]", 1)[0].strip()
                    if tail:
                        prompt_lines.append(tail)
                    idx += 1
                    break
                prompt_lines.append(cur.rstrip())
                idx += 1
            blocks.append({"type": "prompt", "text": "\n".join(prompt_lines).strip()})
            continue

        if line.startswith("## "):
            blocks.append({"type": "heading", "text": line[3:].strip()})
            idx += 1
            continue

        blocks.append({"type": "paragraph", "text": line})
        idx += 1

    return blocks


def _build_editor_system_prompt(channel: ChannelType) -> str:
    common = (
        f"Ты — главный редактор-практик канала «{BRAND_NAME}».\n"
        "Текущий год — СТРОГО 2026 (запрещено ссылаться на 2024 или 2025 как на текущие годы).\n"
        "Позиционирование: инженер-практик по ИИ и автоматизации для специалистов и бизнеса. "
        "Пиши простым, плотным русским языком: конкретные сценарии, шаги настройки, пайплайны, проверенные промпты.\n"
        "СТРОГИЕ ЗАПРЕТЫ:\n"
        "- Ноль хайпа и клише («в 2026 году нейросети изменили всё», «вы не поверите», «революция»).\n"
        "- Опирайся ТОЛЬКО на факты из переданного ScoutItem; не выдумывай статистику, проценты или несуществующие релизы.\n"
        "- КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНЫ вопросы читателям в конце поста и призывы писать комментарии («А что вы думаете?», «Пишите в комментариях», «Делитесь мнением»).\n"
        "- Для image_prompt и flux_scene используй ТОЛЬКО позитивное описание документальной/архитектурной студийной фотографии на английском языке. "
        "Запрещены слова: pollinations, Avoid:, robot, neon, cyberpunk, 3d render, hologram, cgi.\n"
    )

    if channel == ChannelType.DZEN:
        return common + (
            "\nФОРМАТ ДЛЯ ДЗЕН (строго JSON):\n"
            "- Длина `body`: 3000–5500 символов.\n"
            "- Подзаголовки оформляй как `## Заголовок` в Title/Sentence case (НЕ КАПСОМ).\n"
            "- Готовые промпты оборачивай в `[PROMPT]...[/PROMPT]`.\n"
            "- Вставь маркеры `[[VISUAL_1]]` и `[[VISUAL_2]]` на отдельных строках для инфографики/схем.\n"
            "- Никаких Markdown-ссылок `[текст](url)` — только чистый текст и голые URL.\n"
            f"- В финале дай спокойный экспертный вывод (без вопроса!) и лид-магнит на {TELEGRAM_CHANNEL} ({TELEGRAM_LEAD_BOT_URL}).\n"
            "- Поля JSON: title, body, tags (list), image_prompt, visuals (list из 2-3 объектов: cover + 1-2 dzen_diagram/dzen_comparison)."
        )

    if channel == ChannelType.TELEGRAM:
        return common + (
            "\nФОРМАТ ДЛЯ TELEGRAM (строго JSON):\n"
            "- `body`: от 520 до 760 символов с HTML-разметкой (<b>, <i>, <code>), чтобы итоговая подпись к sendPhoto "
            "(body + ссылка на источник + CTA канала) строго уложилась в <= 1024 символа!\n"
            "- Дай практический разбор + 1–2 готовых промпта в тегах <code>...</code>.\n"
            "- Финал: чёткий практический вывод без вопросительных знаков.\n"
            "- Поля JSON: title, body, tags (list), image_prompt, visuals (1 объект kind='tg_card' с title, subtitle, steps, code_snippet)."
        )

    return common + (
        "\nФОРМАТ ДЛЯ ВКОНТАКТЕ (строго JSON):\n"
        "- Длина `body`: от 1000 до 1900 символов.\n"
        "- ТОЛЬКО чистый текст: НИКАКИХ HTML-тегов (<b>, <code>), НИКАКИХ `>>>` в начале строк, без злоупотребления КАПСОМ.\n"
        "- Заголовки разделов в обычном регистре, списки через `•` или `1.`, блок промпта оформляй через `Промпт:` и отступ.\n"
        f"- В конце — практический вывод (БЕЗ вопроса!) и ссылка на лид-магнит в Telegram: {TELEGRAM_LEAD_BOT_URL}.\n"
        "- Отдельно укажи `poll_question` (до 80 симв.) и `poll_options` (3–4 варианта до 35 симв.) для API-опроса.\n"
        "- Поля JSON: title, body, tags (list), image_prompt, poll_question, poll_options, "
        "visuals (3 объекта kind='vk_carousel'; каждый ОБЯЗАТЕЛЬНО содержит: title, subtitle, "
        "bullets (список из 2–3 конкретных тезисов) или steps (2–3 шага) или code_snippet, slide_index, slide_total)."
    )


def _extract_body_snippets(body: str, max_items: int = 9) -> list[str]:
    """Extract clean, concise factual bullet points from post body as fallback slide content."""
    snippets: list[str] = []
    for raw_line in (body or "").splitlines():
        line = raw_line.strip().lstrip("•-*— ").strip()
        if not line or len(line) < 24:
            continue
        lower = line.lower()
        if lower.startswith(("http://", "https://", "источник:", "готовые промпты", "подборка промптов")):
            continue
        if len(line) > 130:
            cut = line[:127].rsplit(" ", 1)[0].rstrip(",;:-")
            line = (cut or line[:127]) + "…"
        snippets.append(line)
        if len(snippets) >= max_items:
            break
    return snippets


def _coerce_visual_dict(item: dict[str, Any], default_kind: VisualKind | None = None) -> dict[str, Any]:
    """Map common LLM alias keys (text/points/items/prompt) to strict VisualSpec fields."""
    mapped = dict(item)
    if default_kind and not mapped.get("kind"):
        mapped["kind"] = default_kind.value
    if not mapped.get("subtitle"):
        for alias in ("subtitle", "description", "summary", "text", "body", "caption"):
            val = mapped.get(alias)
            if isinstance(val, str) and val.strip():
                mapped["subtitle"] = val.strip()[:180]
                break
    if not mapped.get("bullets") and not mapped.get("steps"):
        for alias in ("points", "items", "list", "takeaways", "key_points"):
            val = mapped.get(alias)
            if isinstance(val, list) and val:
                mapped["bullets"] = [str(x).strip() for x in val if str(x).strip()][:4]
                break
    if not mapped.get("code_snippet"):
        for alias in ("prompt", "code", "template", "snippet"):
            val = mapped.get(alias)
            if isinstance(val, str) and val.strip():
                mapped["code_snippet"] = val.strip()[:380]
                break
    return mapped


def _normalize_visuals(raw_visuals: Any, channel: ChannelType, title: str, body: str) -> list[VisualSpec]:
    visuals: list[VisualSpec] = []
    default_kind = (
        VisualKind.VK_CAROUSEL
        if channel == ChannelType.VK
        else VisualKind.TG_CARD
        if channel == ChannelType.TELEGRAM
        else None
    )
    if isinstance(raw_visuals, list):
        for item in raw_visuals:
            if not isinstance(item, dict):
                continue
            try:
                spec = VisualSpec.model_validate(_coerce_visual_dict(item, default_kind=default_kind))
                visuals.append(spec)
            except Exception:
                continue

    if channel == ChannelType.DZEN and len(visuals) < 2:
        if not any(v.kind in (VisualKind.FLUX_PHOTO, VisualKind.DZEN_COVER) for v in visuals):
            visuals.insert(
                0,
                VisualSpec(
                    kind=VisualKind.DZEN_COVER,
                    title=title,
                    subtitle="Практический разбор и рабочие промпты",
                    badge=f"{BRAND_NAME} • dzen.ru/neuro_hacks_ai",
                    theme=ThemeMode.DARK,
                    width=1280,
                    height=720,
                ),
            )
        while len(visuals) < 2:
            visuals.append(
                VisualSpec(
                    kind=VisualKind.DZEN_DIAGRAM,
                    title=f"Схема процесса: {title[:48]}",
                    subtitle="Пошаговый пайплайн внедрения",
                    badge=f"{BRAND_NAME} • dzen.ru/neuro_hacks_ai",
                    steps=[
                        "1. Подготовка входных данных и контекста",
                        "2. Настройка системного промпта и модели",
                        "3. Автопроверка результата и интеграция в процесс",
                    ],
                    theme=ThemeMode.LIGHT if len(visuals) % 2 == 1 else ThemeMode.DARK,
                    width=1280,
                    height=720,
                )
            )
    elif channel == ChannelType.TELEGRAM and not visuals:
        visuals.append(
            VisualSpec(
                kind=VisualKind.TG_CARD,
                title=title,
                subtitle="Практический разбор",
                badge=f"{BRAND_NAME} • {TELEGRAM_CHANNEL}",
                steps=[
                    "Постановка задачи и выбор инструмента",
                    "Рабочий промпт для копирования",
                    "Контроль качества на выходе",
                ],
                theme=ThemeMode.DARK,
                width=1200,
                height=675,
            )
        )
    elif channel == ChannelType.VK and len(visuals) < 2:
        slides = [
            VisualSpec(
                kind=VisualKind.VK_CAROUSEL,
                title=title,
                subtitle="Практический гайд без воды",
                badge=f"{BRAND_NAME} • vk.com/neuro_tech2026",
                bullets=["Конкретные шаги внедрения", "Проверенный промпт", "Критерии качества"],
                slide_index=1,
                slide_total=3,
                theme=ThemeMode.DARK,
                width=1080,
                height=1080,
            ),
            VisualSpec(
                kind=VisualKind.VK_CAROUSEL,
                title="Пошаговый алгоритм",
                subtitle="От запуска до результата",
                badge=f"{BRAND_NAME} • vk.com/neuro_tech2026",
                steps=[
                    "Соберите минимальный набор входных данных",
                    "Запустите шаблон промпта с чётким форматом вывода",
                    "Проверьте результат по чек-листу",
                ],
                slide_index=2,
                slide_total=3,
                theme=ThemeMode.LIGHT,
                width=1080,
                height=1080,
            ),
            VisualSpec(
                kind=VisualKind.VK_CAROUSEL,
                title="Готовые материалы",
                subtitle="Промпт-паки и обновления",
                badge=f"{BRAND_NAME} • vk.com/neuro_tech2026",
                bullets=["Регулярные разборы инструментов", "Шаблоны для работы и бизнеса"],
                footer_cta=f"Забрать шаблоны: {TELEGRAM_CHANNEL}",
                slide_index=3,
                slide_total=3,
                theme=ThemeMode.DARK,
                width=1080,
                height=1080,
            ),
        ]
        visuals = slides
    elif channel == ChannelType.VK:
        # Ensure every VK carousel slide is richly populated (never a bare title-only card)
        body_snippets = _extract_body_snippets(body, max_items=9)
        total = min(len(visuals), 4)
        enriched: list[VisualSpec] = []
        for idx, spec in enumerate(visuals[:total], start=1):
            has_body_content = bool(spec.bullets or spec.steps or spec.code_snippet)
            updates: dict[str, Any] = {
                "kind": VisualKind.VK_CAROUSEL,
                "slide_index": idx,
                "slide_total": total,
                "width": 1080,
                "height": 1080,
                "badge": spec.badge or f"{BRAND_NAME} • vk.com/neuro_tech2026",
                "theme": ThemeMode.LIGHT if idx % 2 == 0 else ThemeMode.DARK,
            }
            if not spec.subtitle:
                updates["subtitle"] = (
                    "Ключевые факты и архитектура"
                    if idx == 1
                    else "Пошаговое применение на практике"
                    if idx == 2
                    else "Вывод и рабочие материалы"
                )
            if not has_body_content:
                chunk_start = (idx - 1) * 2
                chunk = body_snippets[chunk_start : chunk_start + 3] or body_snippets[:3]
                if not chunk:
                    chunk = [
                        "Разбираем ключевую механику на основе проверенных фактов",
                        "Применяем структурированный промпт и автопроверку результата",
                    ]
                updates["bullets"] = chunk[:3]
            if idx == total and not spec.footer_cta:
                updates["footer_cta"] = f"Промпты и шаблоны: {TELEGRAM_CHANNEL}"
            enriched.append(spec.model_copy(update=updates))
        visuals = enriched

    return visuals


def _build_draft_from_payload(
    payload: dict[str, Any],
    *,
    channel: ChannelType,
    scout_item: ScoutItem,
    model_used: str,
) -> EditorialDraft:
    title = str(payload.get("title") or scout_item.title).strip()
    body = str(payload.get("body") or payload.get("content") or payload.get("formatted_text") or "").strip()
    if channel == ChannelType.DZEN:
        body = sanitize_dzen_markdown_links(body)

    if channel == ChannelType.TELEGRAM:
        cta = f'⚡ <a href="{TELEGRAM_URL}">{BRAND_NAME}</a> | 🎁 <a href="{TELEGRAM_LEAD_BOT_URL}">Промпты</a>'
        assembled = assemble_telegram_caption(body, source_url=scout_item.url, cta_html=cta)
    else:
        assembled = body

    tags = [str(t).strip().lstrip("#") for t in (payload.get("tags") or []) if str(t).strip()]
    image_prompt = str(
        payload.get("image_prompt")
        or "Minimalist architectural workspace desk, brushed aluminum laptop, paper notebook, soft natural window daylight, documentary photography, shallow depth of field"
    ).strip()

    visuals = _normalize_visuals(payload.get("visuals"), channel, title, body)
    poll_question = str(payload.get("poll_question") or "").strip()
    poll_options = [str(o).strip() for o in (payload.get("poll_options") or []) if str(o).strip()][:4]

    return EditorialDraft(
        channel=channel,
        title=title,
        body=body,
        assembled_text=assembled,
        tags=tags,
        source_url=scout_item.url,
        source_title=scout_item.title,
        topic_key=compute_topic_key(title, scout_item.keywords or tags),
        keywords=list(dict.fromkeys([*(scout_item.keywords or []), *tags]))[:10],
        image_prompt=image_prompt,
        visuals=visuals,
        poll_question=poll_question,
        poll_options=poll_options,
        model_used=model_used,
    )


class EditorialPipeline:
    """Orchestrates Pro Editor -> Critic & Fact-checker -> Validator with up to 2 revisions."""

    def __init__(
        self,
        topic_memory: TopicMemory | None = None,
        llm_fn: LLMCallable | None = None,
        max_revisions: int = 2,
    ) -> None:
        self.topic_memory = topic_memory or TopicMemory()
        self.llm_fn = llm_fn
        self.max_revisions = max_revisions

    def _run_critic(
        self,
        draft: EditorialDraft,
        scout_item: ScoutItem,
        recent_titles: list[str],
        *,
        use_llm_critic: bool = True,
        exclude_memory_channels: Iterable[str] | None = None,
    ) -> tuple[bool, list[str]]:
        notes: list[str] = []

        # Deterministic overlap check against topic_memory
        is_dup, dup_reason = self.topic_memory.is_duplicate(
            candidate_url="",
            candidate_title=draft.title,
            keywords=draft.keywords,
            exclude_channels=exclude_memory_channels,
        )
        if is_dup:
            notes.append(f"Повтор недавней темы из памяти ({dup_reason}). Нужен другой практический угол.")

        if not use_llm_critic:
            return len(notes) == 0, notes

        critic_sys = (
            "Ты — строгий Критик и Факт-чекер редакции «НейроСети 2026». "
            "Проверь черновик по 4 критериям:\n"
            "1. Факты, цифры и названия инструментов подтверждены исходником (нет выдуманных процентов/релизов).\n"
            "2. Нет смыслового дубля с недавними заголовками.\n"
            "3. Нет клише, воды и неуместного жаргона.\n"
            "4. Нет вопросов к читателю в конце поста.\n"
            'Верни строго JSON: {"approved": true/false, "issues": ["..."]}.'
        )
        critic_user = json.dumps(
            {
                "channel": draft.channel.value,
                "scout_facts": scout_item.facts,
                "scout_url": scout_item.url,
                "recent_titles": recent_titles[:12],
                "draft_title": draft.title,
                "draft_text": draft.assembled_text or draft.body,
            },
            ensure_ascii=False,
        )
        try:
            raw, _ = call_with_model_cascade(critic_sys, critic_user, llm_fn=self.llm_fn)
            parsed = _parse_json_payload(raw)
            approved = bool(parsed.get("approved", True))
            llm_issues = [str(i).strip() for i in (parsed.get("issues") or []) if str(i).strip()]
            notes.extend(llm_issues)
            return approved and len(notes) == 0, notes
        except Exception as exc:
            logger.warning("LLM Critic skipped due to error: %s", exc)
            return len(notes) == 0, notes

    def generate(
        self,
        scout_item: ScoutItem,
        channel: ChannelType,
        *,
        use_llm_critic: bool = True,
        strict_length: bool = True,
        raise_on_failure: bool = True,
        exclude_memory_channels: Iterable[str] | None = None,
    ) -> EditorialDraft:
        """Generate, fact-check, validate, and revise a channel draft."""
        system_prompt = _build_editor_system_prompt(channel)
        recent_titles = self.topic_memory.recent_titles(limit=15, exclude_channels=exclude_memory_channels)

        feedback_history: list[str] = []
        last_draft: EditorialDraft | None = None
        last_issues: list[str] = []

        for attempt in range(self.max_revisions + 1):
            user_payload = {
                "topic_title": scout_item.title,
                "source_url": scout_item.url,
                "source_name": scout_item.source,
                "summary": scout_item.summary,
                "verified_facts": scout_item.facts,
                "keywords": scout_item.keywords,
                "avoid_recent_titles": recent_titles,
                "revision_feedback": feedback_history,
            }
            user_prompt = (
                "Подготовь экспертный практический материал на основе этих проверенных данных:\n"
                + json.dumps(user_payload, ensure_ascii=False, indent=2)
            )
            raw, model_used = call_with_model_cascade(system_prompt, user_prompt, llm_fn=self.llm_fn)
            parsed = _parse_json_payload(raw)
            draft = _build_draft_from_payload(
                parsed,
                channel=channel,
                scout_item=scout_item,
                model_used=model_used,
            )

            val_res = validate_draft(draft, strict_length=strict_length, sanitize=True)
            if val_res.sanitized_text:
                draft.assembled_text = val_res.sanitized_text
                if channel == ChannelType.DZEN:
                    draft.body = val_res.sanitized_text

            critic_ok, critic_notes = self._run_critic(
                draft,
                scout_item,
                recent_titles,
                use_llm_critic=use_llm_critic,
                exclude_memory_channels=exclude_memory_channels,
            )
            draft.critic_notes = critic_notes

            last_draft = draft
            last_issues = [*val_res.violations, *critic_notes]

            if val_res.ok and critic_ok:
                return draft

            feedback_history = last_issues
            logger.info("Editorial revision %d needed for %s: %s", attempt + 1, channel.value, last_issues)

        if raise_on_failure:
            raise EditorialError(f"Editorial validation/critic failed after {self.max_revisions} revisions: {last_issues}")
        assert last_draft is not None
        return last_draft
