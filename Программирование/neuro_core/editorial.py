"""Multi-agent Pro Editor + Critic & Fact-Checker pipeline for «НейроСети 2026»."""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Callable, Iterable

from neuro_core.config_shared import (
    BRAND_NAME,
    DZEN_URL,
    TELEGRAM_CHANNEL,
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
    for strict_mode in (True, False):
        try:
            data = json.loads(cleaned, strict=strict_mode)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if match:
        candidate = match.group(0)
        for strict_mode in (True, False):
            try:
                data = json.loads(candidate, strict=strict_mode)
                if isinstance(data, dict):
                    return data
            except json.JSONDecodeError:
                pass
    raise ValueError(f"Unable to parse JSON from LLM output: {cleaned[:200]}")


def _default_gemini_call(model: str, system_prompt: str, user_prompt: str) -> str:
    api_key = get_env("GEMINI_API_KEY")
    if not api_key:
        raise EditorialError("GEMINI_API_KEY is not configured")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=75_000))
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
    return any(
        code in msg
        for code in ("404", "429", "503", "resource_exhausted", "not found", "unavailable", "quota", "timeout", "timed out", "disconnected", "deadline")
    )


def _cloudflare_llm_call(system_prompt: str, user_prompt: str) -> tuple[str, str]:
    """Fallback to Cloudflare Workers AI (Llama 3.3 70B) when Gemini Free Tier quota is exhausted."""
    cf_account = get_env("CF_ACCOUNT_ID", "CLOUDFLARE_ACCOUNT_ID")
    cf_token = get_env("CF_API_TOKEN", "CLOUDFLARE_API_TOKEN")
    if not cf_account or not cf_token:
        raise EditorialError("Cloudflare Workers AI credentials not configured for LLM fallback")

    import requests

    cf_models = (
        "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
        "@cf/qwen/qwen2.5-coder-32b-instruct",
    )
    last_exc: Exception | None = None
    for cf_model in cf_models:
        try:
            url = f"https://api.cloudflare.com/client/v4/accounts/{cf_account}/ai/run/{cf_model}"
            headers = {"Authorization": f"Bearer {cf_token}", "Content-Type": "application/json; charset=utf-8"}
            payload = {
                "messages": [
                    {
                        "role": "system",
                        "content": system_prompt + "\n\nCRITICAL: Return ONLY one valid JSON object, no markdown fences or commentary.",
                    },
                    {"role": "user", "content": user_prompt},
                ],
                "max_tokens": 4096,
                "temperature": 0.45,
                "response_format": {"type": "json_object"},
            }
            resp = requests.post(url, headers=headers, json=payload, timeout=90)
            resp.raise_for_status()
            data = resp.json()
            result = data.get("result") or {}
            text = result.get("response")
            if isinstance(text, dict):
                return json.dumps(text, ensure_ascii=False), cf_model
            if not text:
                choices = result.get("choices") or []
                if choices and isinstance(choices[0], dict):
                    text = ((choices[0].get("message") or {}).get("content")) or ""
            if isinstance(text, str) and text.strip():
                return text, cf_model
        except Exception as exc:
            last_exc = exc
            logger.warning("Cloudflare fallback model %s failed: %s", cf_model, exc)
    raise EditorialError(f"Cloudflare LLM fallback failed: {last_exc}")


def call_with_model_cascade(
    system_prompt: str,
    user_prompt: str,
    *,
    llm_fn: LLMCallable | None = None,
    models: list[str] | None = None,
) -> tuple[str, str]:
    """Call LLM across configured model cascade, retrying transient 503 spikes and falling back to CF Workers AI."""
    caller = llm_fn or _default_gemini_call
    cascade = models or get_editorial_model_cascade()
    last_exc: Exception | None = None
    max_503_retries = 1 if llm_fn is None else 0
    for model in cascade:
        for retry in range(max_503_retries + 1):
            try:
                raw = caller(model, system_prompt, user_prompt)
                return raw, model
            except Exception as exc:
                last_exc = exc
                msg = str(exc).lower()
                if retry < max_503_retries and ("503" in msg or "unavailable" in msg):
                    logger.warning("Editorial model %s returned 503, retrying in 8s...", model)
                    time.sleep(8)
                    continue
                logger.warning("Editorial model %s failed: %s", model, exc)
                if not _is_retryable_model_error(exc) and llm_fn is not None:
                    raise
                break
    if llm_fn is None:
        try:
            logger.warning("All Gemini models exhausted (%s); switching to Cloudflare Workers AI 70B fallback...", last_exc)
            return _cloudflare_llm_call(system_prompt, user_prompt)
        except Exception as cf_exc:
            logger.warning("Cloudflare LLM fallback also failed: %s", cf_exc)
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
        "Пиши простым, плотным русским языком: конкретные сценарии, шаги настройки, пайплайны, проверенные промпты. "
        "Поле `title` ОБЯЗАТЕЛЬНО пиши на русском языке (англоязычные заголовки переводи и адаптируй под русскоязычную аудиторию).\n"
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
            "- Длина `body`: 3200–5500 символов.\n"
            "- Подзаголовки оформляй как `## Заголовок` в Title/Sentence case (НЕ КАПСОМ).\n"
            "- Готовые промпты оборачивай в `[PROMPT]...[/PROMPT]`.\n"
            "- ОБЯЗАТЕЛЬНО разбавляй текст визуалами: вставь маркеры `[[VISUAL_1]]`, `[[VISUAL_2]]` и `[[VISUAL_3]]` "
            "на отдельных строках равномерно между разделами (ритм: введение → раздел → [[VISUAL_1]] → раздел → [[VISUAL_2]] → раздел → [[VISUAL_3]] → вывод).\n"
            "- Никаких Markdown-ссылок `[текст](url)` — только чистый текст и голые URL.\n"
            "- НИКАКИХ ссылок на ботов (запрещено упоминать OtchetDzenBot или любые боты).\n"
            f"- В финале дай спокойный экспертный вывод (без вопроса!) и направь читателей за шпаргалками, документами промптов и короткими видео прямо в наш Telegram-канал {TELEGRAM_CHANNEL}: {TELEGRAM_URL}\n"
            "- Поля JSON: title, body, tags (list), image_prompt, visuals (list из 4 объектов: "
            "1) kind='dzen_cover' с flux_scene на английском строго по теме статьи; "
            "2) kind='dzen_diagram' (для [[VISUAL_1]]: реальная схема процесса/архитектуры с 3–4 конкретными шагами из статьи); "
            "3) kind='flux_photo' (для [[VISUAL_2]]: вторая тематическая документальная иллюстрация на английском в flux_scene); "
            "4) kind='dzen_diagram' или 'dzen_comparison' (для [[VISUAL_3]]: практический чек-лист/таблица сравнения/ключевой промпт))."
        )

    if channel == ChannelType.TELEGRAM:
        return common + (
            "\nФОРМАТ ДЛЯ TELEGRAM (строго JSON):\n"
            "- `body`: от 520 до 760 символов с HTML-разметкой (<b>, <i>, <code>), чтобы итоговая подпись к sendPhoto "
            "(body + ссылка на источник + CTA канала) строго уложилась в <= 1024 символа!\n"
            "- Дай практический разбор + 1–2 готовых промпта в тегах <code>...</code>.\n"
            "- Финал: чёткий практический вывод без вопросительных знаков и без ссылок на ботов.\n"
            "- Поля JSON: title, body, tags (list), image_prompt, visuals (1 объект kind='tg_card' с title, subtitle, steps, code_snippet)."
        )

    return common + (
        "\nФОРМАТ ДЛЯ ВКОНТАКТЕ (строго JSON):\n"
        "- Длина `body`: от 1000 до 1900 символов.\n"
        "- ТОЛЬКО чистый текст: НИКАКИХ HTML-тегов (<b>, <code>), НИКАКИХ `>>>` в начале строк, без злоупотребления КАПСОМ.\n"
        "- Заголовки разделов в обычном регистре, списки через `•` или `1.`, короткие читабельные абзацы, блок промпта через `Промпт:` и отступ.\n"
        "- КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО упоминать любых Telegram-ботов (включая OtchetDzenBot).\n"
        f"- В конце — практический вывод (БЕЗ вопроса!) и ссылки на наши каналы: "
        f"шпаргалки, документы промптов и видео в Telegram-канале {TELEGRAM_CHANNEL} ({TELEGRAM_URL}), "
        f"а полные подробные статьи — в Дзене ({DZEN_URL}).\n"
        "- Отдельно укажи `poll_question` (до 80 симв.) и `poll_options` (3–4 варианта до 35 симв.) для API-опроса.\n"
        "- Поля JSON: title, body, tags (list), image_prompt, poll_question, poll_options, "
        "visuals (4 объекта: 1-й — тематическая иллюстрация kind='flux_photo' с flux_scene на английском по теме поста; "
        "затем 3 объекта kind='vk_carousel', каждый ОБЯЗАТЕЛЬНО содержит: title, subtitle, "
        "bullets (2–3 конкретных тезиса) или steps (2–3 шага) или code_snippet, slide_index, slide_total)."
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


def _clip_words_clean(text: str, max_len: int) -> str:
    clean = " ".join((text or "").split()).strip()
    if len(clean) <= max_len:
        return clean
    cut = clean[:max_len].rstrip(" ,.;:—-")
    if " " in cut:
        cand = cut.rsplit(" ", 1)[0].rstrip(" ,.;:—-")
        if len(cand) >= max(10, max_len // 3):
            return cand
    return cut


def _sanitize_bot_links(text: str) -> str:
    """Replace any stray Telegram bot URLs (?start=prompts2026 / OtchetDzenBot) with direct channel URL."""
    cleaned = re.sub(
        r"https?://t\.me/[A-Za-z0-9_]*[Bb]ot\b(?:\?[^\s)<\"']*)?",
        TELEGRAM_URL,
        text or "",
    )
    cleaned = re.sub(
        r"https?://t\.me/neuro_tech2026\?start=[^\s)<\"']*",
        TELEGRAM_URL,
        cleaned,
    )
    cleaned = re.sub(r"@OtchetDzenBot\b", TELEGRAM_CHANNEL, cleaned, flags=re.IGNORECASE)
    return cleaned


def _ensure_dzen_visual_markers(body: str, inline_count: int = 3) -> str:
    """Ensure [[VISUAL_1]]..[[VISUAL_N]] appear evenly across Dzen sections (text -> visual -> text -> visual)."""
    if inline_count <= 0:
        return body
    missing = [idx for idx in range(1, inline_count + 1) if f"[[VISUAL_{idx}]]" not in body]
    if not missing:
        return body

    paragraphs = [p for p in re.split(r"\n\s*\n", body.strip()) if p.strip()]
    if len(paragraphs) < 2:
        return body + "\n\n" + "\n\n".join(f"[[VISUAL_{idx}]]" for idx in missing)

    # Spread missing markers evenly across the middle paragraphs (never before intro or after final CTA)
    total = len(paragraphs)
    insert_positions: list[tuple[int, int]] = []
    for pos_i, vis_idx in enumerate(missing, start=1):
        slot = max(1, min(total - 1, round(total * pos_i / (len(missing) + 1))))
        insert_positions.append((slot, vis_idx))

    for slot, vis_idx in sorted(insert_positions, key=lambda x: x[0], reverse=True):
        paragraphs.insert(slot, f"[[VISUAL_{vis_idx}]]")
    return "\n\n".join(paragraphs)


def _normalize_visuals(
    raw_visuals: Any,
    channel: ChannelType,
    title: str,
    body: str,
    image_prompt: str = "",
) -> list[VisualSpec]:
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

    body_snippets = _extract_body_snippets(body, max_items=9)
    short_title = _clip_words_clean(title, 44)

    if channel == ChannelType.DZEN:
        # Ensure rich 4-visual rhythm: Cover FLUX + Diagram 1 + Thematic FLUX 2 + Checklist/Summary Diagram 3
        if not visuals or visuals[0].kind not in (VisualKind.FLUX_PHOTO, VisualKind.DZEN_COVER):
            visuals.insert(
                0,
                VisualSpec(
                    kind=VisualKind.DZEN_COVER,
                    title=_clip_words_clean(title, 76),
                    subtitle="Практический разбор и рабочие промпты",
                    badge=f"{BRAND_NAME} • dzen.ru/neuro_hacks_ai",
                    flux_scene=image_prompt,
                    theme=ThemeMode.DARK,
                    width=1280,
                    height=720,
                ),
            )
        else:
            cover = visuals[0]
            visuals[0] = cover.model_copy(
                update={
                    "title": _clip_words_clean(cover.title or title, 76),
                    "flux_scene": cover.flux_scene or image_prompt,
                    "width": 1280,
                    "height": 720,
                }
            )

        if len(visuals) < 2:
            steps_1 = body_snippets[:3] or [
                "Сбор входных данных и чёткой постановки задачи",
                "Настройка системного промпта и параметров модели",
                "Проверка результата по критериям и интеграция",
            ]
            visuals.append(
                VisualSpec(
                    kind=VisualKind.DZEN_DIAGRAM,
                    title=f"Схема процесса: {short_title}",
                    subtitle="Ключевые этапы внедрения",
                    badge=f"{BRAND_NAME} • dzen.ru/neuro_hacks_ai",
                    steps=steps_1[:3],
                    theme=ThemeMode.LIGHT,
                    width=1280,
                    height=720,
                )
            )
        if len(visuals) < 3:
            second_scene = (
                f"{image_prompt}, second angle close-up editorial view, architectural workspace details, soft natural light"
                if image_prompt
                else "Clean modern engineering desk close-up with notebook diagram and matte laptop, soft daylight, documentary photography"
            )
            visuals.append(
                VisualSpec(
                    kind=VisualKind.FLUX_PHOTO,
                    title=f"Разбор на практике: {short_title}",
                    subtitle="Прикладной сценарий применения",
                    badge=f"{BRAND_NAME} • dzen.ru/neuro_hacks_ai",
                    flux_scene=second_scene,
                    theme=ThemeMode.DARK,
                    width=1280,
                    height=720,
                )
            )
        if len(visuals) < 4:
            steps_3 = body_snippets[3:6] or body_snippets[:3] or [
                "Проверьте входной контекст и ограничения формата",
                "Запустите шаблон промпта на тестовом кейсе",
                "Зафиксируйте метрики качества и перенесите в работу",
            ]
            visuals.append(
                VisualSpec(
                    kind=VisualKind.DZEN_DIAGRAM,
                    title="Чек-лист внедрения",
                    subtitle=f"Шпаргалка по теме: {short_title}",
                    badge=f"{BRAND_NAME} • dzen.ru/neuro_hacks_ai",
                    steps=steps_3[:3],
                    footer_cta=f"Шпаргалки и видео: {TELEGRAM_CHANNEL}",
                    theme=ThemeMode.DARK,
                    width=1280,
                    height=720,
                )
            )
        # Clean word boundaries across all Dzen visuals
        cleaned_dzen: list[VisualSpec] = []
        for idx, spec in enumerate(visuals[:4]):
            cleaned_dzen.append(
                spec.model_copy(
                    update={
                        "title": _clip_words_clean(spec.title or title, 72),
                        "subtitle": _clip_words_clean(spec.subtitle or "", 104),
                        "width": 1280,
                        "height": 720,
                    }
                )
            )
        visuals = cleaned_dzen
    elif channel == ChannelType.TELEGRAM and not visuals:
        visuals.append(
            VisualSpec(
                kind=VisualKind.TG_CARD,
                title=_clip_words_clean(title, 72),
                subtitle="Практический разбор",
                badge=f"{BRAND_NAME} • {TELEGRAM_CHANNEL}",
                steps=body_snippets[:3]
                or [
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
        visuals = [
            VisualSpec(
                kind=VisualKind.FLUX_PHOTO,
                title=_clip_words_clean(title, 72),
                subtitle="Тематическая обложка",
                badge=f"{BRAND_NAME} • vk.com/neuro_tech2026",
                flux_scene=image_prompt,
                theme=ThemeMode.DARK,
                width=1080,
                height=1080,
            ),
            VisualSpec(
                kind=VisualKind.VK_CAROUSEL,
                title=_clip_words_clean(title, 68),
                subtitle="Ключевые факты без воды",
                badge=f"{BRAND_NAME} • vk.com/neuro_tech2026",
                bullets=body_snippets[:3] or ["Конкретные шаги внедрения", "Проверенный промпт", "Критерии качества"],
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
                steps=body_snippets[3:6]
                or [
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
                title="Шпаргалки, файлы и видео",
                subtitle="Дополнительные материалы канала",
                badge=f"{BRAND_NAME} • vk.com/neuro_tech2026",
                bullets=[
                    "Готовые документы с промптами и короткими видео — в Telegram @neuro_tech2026",
                    "Подробные разборы и схемы — в Дзене dzen.ru/neuro_hacks_ai",
                ],
                footer_cta=f"Плюшки и видео: {TELEGRAM_CHANNEL}",
                slide_index=3,
                slide_total=3,
                theme=ThemeMode.DARK,
                width=1080,
                height=1080,
            ),
        ]
    elif channel == ChannelType.VK:
        # Preserve optional leading FLUX thematic photo (1080x1080) and richly populate all VK carousel slides
        flux_items = [v for v in visuals if v.kind in (VisualKind.FLUX_PHOTO, VisualKind.DZEN_COVER)][:1]
        carousel_items = [v for v in visuals if v.kind not in (VisualKind.FLUX_PHOTO, VisualKind.DZEN_COVER)]
        enriched: list[VisualSpec] = []
        for f_spec in flux_items:
            enriched.append(
                f_spec.model_copy(
                    update={
                        "kind": VisualKind.FLUX_PHOTO,
                        "title": _clip_words_clean(f_spec.title or title, 68),
                        "flux_scene": f_spec.flux_scene or image_prompt,
                        "width": 1080,
                        "height": 1080,
                    }
                )
            )
        max_carousel = 4 - len(enriched)
        total = min(len(carousel_items), max_carousel)
        for idx, spec in enumerate(carousel_items[:total], start=1):
            has_body_content = bool(spec.bullets or spec.steps or spec.code_snippet)
            updates: dict[str, Any] = {
                "kind": VisualKind.VK_CAROUSEL,
                "title": _clip_words_clean(spec.title or title, 68),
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
                updates["footer_cta"] = f"Плюшки, файлы и видео: {TELEGRAM_CHANNEL}"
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
    body = _sanitize_bot_links(
        str(payload.get("body") or payload.get("content") or payload.get("formatted_text") or "").strip()
    )
    tags = [str(t).strip().lstrip("#") for t in (payload.get("tags") or []) if str(t).strip()]
    image_prompt = str(
        payload.get("image_prompt")
        or "Minimalist architectural workspace desk, brushed aluminum laptop, paper notebook, soft natural window daylight, documentary photography, shallow depth of field"
    ).strip()

    visuals = _normalize_visuals(payload.get("visuals"), channel, title, body, image_prompt=image_prompt)
    if channel == ChannelType.DZEN:
        body = sanitize_dzen_markdown_links(body)
        body = _ensure_dzen_visual_markers(body, inline_count=max(0, len(visuals) - 1))

    if channel == ChannelType.TELEGRAM:
        cta = f'⚡ <a href="{TELEGRAM_URL}">{BRAND_NAME}</a> | 📖 <a href="{DZEN_URL}">Статьи в Дзене</a>'
        assembled = assemble_telegram_caption(body, source_url=scout_item.url, cta_html=cta)
    else:
        assembled = body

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
