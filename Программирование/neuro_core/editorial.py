"""Human first-person editorial pipeline + strict quality stop-gate for «НейроСети 2027»."""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Callable, Iterable

from neuro_core.config_shared import (
    BRAND_NAME,
    CLOUDFLARE_TEXT_MODELS,
    DZEN_URL,
    TELEGRAM_CHANNEL,
    TELEGRAM_CAPTION_MAX_LEN,
    TELEGRAM_TEXT_MAX_LEN,
    TELEGRAM_URL,
    VK_URL,
    WEEKLY_RUBRICS,
    get_current_year,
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
    """Raised when editorial generation fails Critic/Validator after max revisions (quality stop-gate)."""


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
            temperature=0.65,
        ),
    )
    return response.text or "{}"


def _is_retryable_model_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        code in msg
        for code in (
            "400",
            "404",
            "429",
            "503",
            "resource_exhausted",
            "not found",
            "unavailable",
            "quota",
            "timeout",
            "timed out",
            "disconnected",
            "deadline",
            "location is not supported",
            "failed_precondition",
        )
    )


def _cloudflare_llm_call(system_prompt: str, user_prompt: str) -> tuple[str, str]:
    """High-quality Cloudflare Workers AI fallback (GPT-OSS-120B -> Qwen 3.8 27B -> Llama 3.3 70B)."""
    cf_account = get_env("CF_ACCOUNT_ID", "CLOUDFLARE_ACCOUNT_ID")
    cf_token = get_env("CF_API_TOKEN", "CLOUDFLARE_API_TOKEN")
    if not cf_account or not cf_token:
        raise EditorialError("Cloudflare Workers AI credentials not configured for LLM fallback")

    import requests

    last_exc: Exception | None = None
    for cf_model in CLOUDFLARE_TEXT_MODELS:
        try:
            url = f"https://api.cloudflare.com/client/v4/accounts/{cf_account}/ai/run/{cf_model}"
            headers = {"Authorization": f"Bearer {cf_token}", "Content-Type": "application/json; charset=utf-8"}
            payload: dict[str, Any] = {
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            system_prompt
                            + "\n\nCRITICAL: Return ONLY one valid JSON object in UTF-8 without markdown fences, "
                            "thinking blocks, or extra commentary."
                        ),
                    },
                    {"role": "user", "content": user_prompt},
                ],
                "max_tokens": 4096,
                "temperature": 0.6,
            }
            if "llama" in cf_model:
                payload["response_format"] = {"type": "json_object"}
            resp = requests.post(url, headers=headers, json=payload, timeout=95)
            resp.raise_for_status()
            data = resp.json()
            result = data.get("result") or {}
            text = result.get("response")
            if isinstance(text, dict):
                return json.dumps(text, ensure_ascii=False), cf_model
            if not text:
                choices = result.get("choices") or []
                if choices and isinstance(choices[0], dict):
                    msg = choices[0].get("message") or {}
                    text = msg.get("content") or ""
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
    """Call LLM across configured Gemini cascade, falling back cleanly to Cloudflare GPT-OSS-120B / Qwen 3.8."""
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
            logger.warning("Gemini cascade unavailable (%s); switching to Cloudflare Workers AI (GPT-OSS-120B)...", last_exc)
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


def _build_editor_system_prompt(
    channel: ChannelType,
    *,
    rubric: str = "tool_review",
    post_format: str = "photo",
    dzen_article_url: str = "",
) -> str:
    year = get_current_year()
    rubric_info = WEEKLY_RUBRICS.get(rubric, WEEKLY_RUBRICS["tool_review"])
    dzen_link = dzen_article_url.strip() or DZEN_URL

    common = (
        f"Ты — автор личного блога-практика «{BRAND_NAME}» (текущий год: {year}).\n"
        "ГОЛОС И СТИЛЬ АВТОРА:\n"
        "- Пишешь ОТ ПЕРВОГО ЛИЦА без упоминания своего имени («проверил на реальной задаче», «сначала отнёсся скептически», «вот где реально экономит время, а вот где косячит»).\n"
        "- Аудитория — широкая: обычные специалисты, менеджеры, предприниматели. Объясняй простым живым русским языком, БЕЗ перегруза программистским жаргоном (не используй слова MCP, SDK, TUI, iPaaS, Kubernetes, self-hosted, если без них можно сказать по-человечески).\n"
        "- Всегда давай честный взгляд: 1–2 конкретных минуса или ограничения инструмента делают текст живым и вызывают доверие.\n"
        "- Поле `title` ОБЯЗАТЕЛЬНО на естественном русском языке (никаких английских заголовков!).\n"
        "- Все готовые промпты внутри `[PROMPT]...[/PROMPT]` и `<code>...</code> пиши СТРОГО на чистом грамотном русском языке (никакого «You are a business analyst...» — читатели русскоязычные!).\n"
        "- Запрещены школьно-рефератные штампы: НИКОГДА не пиши подзаголовки «Введение», «Заключение», «Вывод», «Итоги», «Примеры промптов» и фразы вроде «мощный инструмент искусственного интеллекта», «раскрыть творческий потенциал», «усилить возможности команды».\n"
        "- Опирайся только на переданный первоисточник и здравую практику; не выдумывай фейковую статистику и проценты.\n"
        "- НЕ используй дешёвый байт на комментарии в конце («А что вы думаете?», «Пишите в комментариях», «Делитесь мнением»).\n"
        "- `image_prompt` и `flux_scene` пиши ТОЛЬКО на английском: это должна быть осмысленная редакционная метафора темы в стиле журнальной иллюстрации (warm editorial magazine illustration / textured paper risograph / studio still life with symbolic objects, warm cream & terracotta & slate blue palette, zero text, no words, no letters). "
        "СТРОГО ЗАПРЕЩЕНЫ штампы: laptop on desk, coffee cup, robot, neon, cyberpunk, 3d render, hologram, glowing brain, pollinations, Avoid:.\n"
        f"\nРУБРИКА ВЫПУСКА: «{rubric_info['label']}» — {rubric_info['goal']}\n"
    )

    if channel == ChannelType.DZEN:
        return common + (
            "\nФОРМАТ ДЛЯ ДЗЕН (строго JSON):\n"
            "- Длина `body`: 3200–5200 символов живого, плотного разбора без воды.\n"
            "- Начинай сразу с цепляющего живого захода из практики (1–2 коротких абзаца), а НЕ с определения термина.\n"
            "- Подзаголовки `## ...` — конкретные, смысловые и живые (например: `## Где инструмент реально экономит час`, `## Три подвоха, на которых я обжёгся`, `## Рабочий промпт, который можно скопировать сейчас`).\n"
            "- Включи минимум один сильный, развёрнутый рабочий промпт (от 180 до 500 символов) с ролью, шагами и плейсхолдерами `[ВАШИ ДАННЫЕ]` внутри `[PROMPT]...[/PROMPT]`.\n"
            "- Вставь маркеры `[[VISUAL_1]]` и `[[VISUAL_2]]` на отдельных строках между разделами (2 встроенных визуала + обложка = 3 картинки, без перегруза).\n"
            "- НИКАКИХ Markdown-ссылок `[текст](url)`, НИКАКИХ звёздочек `**жирный**` (редактор Дзена оставляет звёздочки как мусор!) и никаких упоминаний Telegram-ботов.\n"
            f"- В финале дай сильный практический итог от первого лица (без вопроса!) и органично направь читателя в наш Telegram-канал {TELEGRAM_CHANNEL} ({TELEGRAM_URL}), где уже лежит короткая выжимка и готовый промпт для копирования в один клик именно по этой теме.\n"
            "- Поля JSON: title, body, ready_prompt (чистый текст лучшего промпта из статьи), takeaways (список из 3 коротких выводов до 70 символов каждый), tags (4–5 русских тегов), image_prompt, "
            "visuals (ровно 3 живых превью-визуала БЕЗ таблиц и длинных абзацев: "
            "1) kind='dzen_cover': title = УДАРНЫЙ короткий тезис превью (строго 3–6 слов!), subtitle = короткая подпись до 7 слов, flux_scene = живая кинематографичная сцена на английском; "
            "2) kind='flux_photo' (для [[VISUAL_1]]): title = главный инсайт раздела (3–6 слов), subtitle = 1 короткая мысль до 7 слов, flux_scene = другая живая сцена на английском; "
            "3) kind='flux_photo' (для [[VISUAL_2]]): title = главный вывод / лайфхак (3–6 слов), subtitle = 1 короткая фраза до 7 слов, flux_scene = третья живая сцена на английском)."
        )

    if channel == ChannelType.TELEGRAM:
        if post_format == "text":
            return common + (
                "\nФОРМАТ ДЛЯ TELEGRAM — РАЗВЁРНУТЫЙ АВТОРСКИЙ РАЗБОР / ПОДБОРКА (строго JSON, sendMessage без картинки):\n"
                "- Длина `body`: 1250–2100 символов с выразительной HTML-разметкой (<b>жирные акценты</b>, <i>курсивные личные ремарки и наблюдения</i>, <blockquote>выделенная мысль или мини-вывод</blockquote>, <code>копируемый промпт</code>, <blockquote expandable>если промпт длинный</blockquote>). НЕ используй Markdown-звёздочки `**` и НЕ используй слово «шпаргалка»!\n"
                "- Структура живого авторского канала:\n"
                "  1. Сильный заголовок в <b>...</b> (1 строка).\n"
                "  2. 2–3 коротких абзаца личного разбора с курсивными ремарками <i>...</i>: в чём суть, что я проверил, главный плюс и честный минус.\n"
                "  3. Пошаговый алгоритм или развёрнутый готовый промпт НА РУССКОМ ЯЗЫКЕ внутри <code>...</code> (или <blockquote expandable>...</blockquote expandable>), чтобы читатель скопировал в 1 клик.\n"
                "  4. Короткий практический вывод в <blockquote>...</blockquote> (без вопроса и БЕЗ ручной вставки URL — футер со ссылкой на Дзен добавится автоматически!).\n"
                "- Поля JSON: title, body, ready_prompt, takeaways (3 коротких тезиса), tags (2–3 тега), image_prompt."
            )
        return common + (
            "\nФОРМАТ ДЛЯ TELEGRAM — КОРОТКАЯ ЖИВАЯ ЗАМЕТКА С ПРЕВЬЮ-КАРТИНКОЙ (строго JSON, sendPhoto):\n"
            "- Длина `body`: СТРОГО от 420 до 640 символов HTML (<b>, <i>, <code>) — НЕ больше 640 символов, чтобы вся подпись с разметкой и футером гарантированно уложилась в <= 900 символов без сжатия! НЕ используй `**` и НЕ используй слово «шпаргалка».\n"
            "- Структура с воздухом и живым ритмом (разделяй абзацы пустой строкой \\n\\n):\n"
            "  1. Заголовок в <b>...</b>.\n"
            "  2. 2 коротких абзаца личного наблюдения с курсивным акцентом <i>...</i> (реальная польза + 1 честный минус).\n"
            "  3. 1 короткий рабочий промпт НА РУССКОМ (1–2 предложения в <code>...</code>) и 1 строка вывода без вопроса и без URL.\n"
            "- Поля JSON: title, body, ready_prompt, takeaways (3 коротких тезиса), tags (2–3 тега), "
            "image_prompt (живая метафоричная сцена на английском — без ноутбуков и кофе!)."
        )

    # VK format
    vk_visual_instruction = (
        "visuals (3 живых превью-слайда kind='vk_carousel' БЕЗ таблиц и стен текста: "
        "каждый содержит title = короткий ударный тезис 3–6 слов, subtitle = 1 короткая фраза до 7 слов, "
        "и уникальную живую сцену `flux_scene` на английском!)"
        if post_format == "carousel"
        else "visuals (1 живая превью-картинка kind='flux_photo': title = короткий тезис 3–6 слов, subtitle = до 7 слов, `flux_scene` = живая сцена на английском)"
    )
    return common + (
        "\nФОРМАТ ДЛЯ ВКОНТАКТЕ (строго JSON):\n"
        "- Длина `body`: от 1050 до 1750 символов живого человеческого текста.\n"
        "- ТОЛЬКО чистый текст: НИКАКИХ HTML-тегов (<b>, <code>), НИКАКИХ `>>>`, без КАПСА.\n"
        "- Короткие абзацы по 2–4 строки, списки через `•` или `1.`, промпт аккуратным блоком после строки `Промпт:`.\n"
        "- Честный тон практика от первого лица: что проверил, что работает, в чём подвох.\n"
        f"- В конце органичный блок перелинковки (БЕЗ ботов и БЕЗ вопроса читателю!):\n"
        f"  Полный подробный разбор с примерами выложил в Дзене: {dzen_link}\n"
        f"  Короткие разборы и готовые промпты в один клик — в Telegram {TELEGRAM_CHANNEL}: {TELEGRAM_URL}\n"
        "- Если тема располагает к живому опросу (например, выбор инструмента или сценария), заполни `poll_question` (до 75 симв.) и `poll_options` (3–4 живых варианта до 32 симв.). Если опрос не нужен — оставь пустыми.\n"
        f"- Поля JSON: title, body, ready_prompt, takeaways (3 тезиса), tags (3–4 тега), image_prompt, poll_question, poll_options, {vk_visual_instruction}."
    )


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


def _clean_card_line(text: str, max_len: int = 88) -> str:
    """Strip any stray Markdown headings/markers so cards never show '## ' or raw tokens."""
    cleaned = re.sub(r"^#+\s*", "", (text or "").strip())
    cleaned = cleaned.replace("[PROMPT]", "").replace("[/PROMPT]", "")
    cleaned = re.sub(r"\[\[VISUAL_\d+\]\]", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip("•-*— ")
    return _clip_words_clean(cleaned, max_len)


def _sanitize_bot_links(text: str) -> str:
    """Replace any stray Telegram bot URLs with direct channel URL."""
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


def _extract_ready_prompt(body: str, explicit_prompt: str = "") -> str:
    if explicit_prompt and len(explicit_prompt.strip()) >= 30:
        return explicit_prompt.strip()
    m = re.search(r"\[PROMPT\](.*?)\[/PROMPT\]", body or "", flags=re.DOTALL)
    if m:
        return m.group(1).strip()
    m_code = re.search(r"<code>(.*?)</code>", body or "", flags=re.DOTALL)
    if m_code:
        return m_code.group(1).strip()
    return ""


def _ensure_dzen_visual_markers(body: str, inline_count: int = 2) -> str:
    """Ensure [[VISUAL_1]]..[[VISUAL_N]] appear evenly across Dzen sections."""
    if inline_count <= 0:
        return body
    missing = [idx for idx in range(1, inline_count + 1) if f"[[VISUAL_{idx}]]" not in body]
    if not missing:
        return body

    paragraphs = [p for p in re.split(r"\n\s*\n", body.strip()) if p.strip()]
    if len(paragraphs) < 2:
        return body + "\n\n" + "\n\n".join(f"[[VISUAL_{idx}]]" for idx in missing)

    total = len(paragraphs)
    insert_positions: list[tuple[int, int]] = []
    for pos_i, vis_idx in enumerate(missing, start=1):
        slot = max(1, min(total - 1, round(total * pos_i / (len(missing) + 1))))
        insert_positions.append((slot, vis_idx))

    for slot, vis_idx in sorted(insert_positions, key=lambda x: x[0], reverse=True):
        paragraphs.insert(slot, f"[[VISUAL_{vis_idx}]]")
    return "\n\n".join(paragraphs)


def _coerce_visual_dict(item: dict[str, Any], default_kind: VisualKind | None = None) -> dict[str, Any]:
    mapped = dict(item)
    if default_kind and not mapped.get("kind"):
        mapped["kind"] = default_kind.value
    if not mapped.get("subtitle"):
        for alias in ("subtitle", "description", "summary", "text", "caption"):
            val = mapped.get(alias)
            if isinstance(val, str) and val.strip():
                mapped["subtitle"] = _clean_card_line(val, 110)
                break
    if not mapped.get("bullets") and not mapped.get("steps"):
        for alias in ("points", "items", "list", "takeaways", "key_points"):
            val = mapped.get(alias)
            if isinstance(val, list) and val:
                mapped["bullets"] = [_clean_card_line(str(x), 88) for x in val if str(x).strip()][:4]
                break
    if not mapped.get("code_snippet"):
        for alias in ("prompt", "code", "template", "snippet"):
            val = mapped.get(alias)
            if isinstance(val, str) and val.strip():
                mapped["code_snippet"] = val.strip()[:360]
                break
    return mapped


def _normalize_visuals(
    raw_visuals: Any,
    channel: ChannelType,
    title: str,
    body: str,
    *,
    takeaways: list[str] | None = None,
    image_prompt: str = "",
    post_format: str = "photo",
) -> list[VisualSpec]:
    visuals: list[VisualSpec] = []
    default_kind = (
        VisualKind.VK_CAROUSEL
        if channel == ChannelType.VK and post_format == "carousel"
        else VisualKind.FLUX_PHOTO
    )
    if isinstance(raw_visuals, list):
        for item in raw_visuals:
            if not isinstance(item, dict):
                continue
            try:
                spec = VisualSpec.model_validate(_coerce_visual_dict(item, default_kind=default_kind))
                # Scrub any stray Markdown out of every field
                spec = spec.model_copy(
                    update={
                        "title": _clean_card_line(spec.title or title, 72),
                        "subtitle": _clean_card_line(spec.subtitle or "", 104),
                        "steps": [_clean_card_line(s, 88) for s in spec.steps if _clean_card_line(s, 88)][:4],
                        "bullets": [_clean_card_line(b, 88) for b in spec.bullets if _clean_card_line(b, 88)][:4],
                    }
                )
                visuals.append(spec)
            except Exception:
                continue

    clean_takeaways = [_clean_card_line(t, 88) for t in (takeaways or []) if _clean_card_line(t, 88)]

    if channel == ChannelType.DZEN:
        # Clean 3-visual rhythm: Editorial Cover (FLUX.2 / Leonardo) + 1 Diagram + 1 Comparison/Checklist
        if not visuals or visuals[0].kind not in (VisualKind.FLUX_PHOTO, VisualKind.DZEN_COVER):
            visuals.insert(
                0,
                VisualSpec(
                    kind=VisualKind.DZEN_COVER,
                    title=_clean_card_line(title, 72),
                    subtitle="",
                    badge=BRAND_NAME,
                    flux_scene=image_prompt,
                    theme=ThemeMode.LIGHT,
                    width=1280,
                    height=720,
                ),
            )
        else:
            cover = visuals[0]
            visuals[0] = cover.model_copy(
                update={
                    "kind": VisualKind.DZEN_COVER,
                    "title": _clean_card_line(cover.title or title, 72),
                    "flux_scene": cover.flux_scene or image_prompt,
                    "width": 1280,
                    "height": 720,
                }
            )

        if len(visuals) < 2:
            visuals.append(
                VisualSpec(
                    kind=VisualKind.FLUX_PHOTO,
                    title=_clean_card_line(clean_takeaways[0] if clean_takeaways else "Как сэкономить час на рутине", 52),
                    subtitle=_clean_card_line(clean_takeaways[1] if len(clean_takeaways) > 1 else "Главная мысль на практике", 68),
                    badge=BRAND_NAME,
                    flux_scene=image_prompt,
                    theme=ThemeMode.DARK,
                    width=1280,
                    height=720,
                    extra={"pill": "ИНСАЙТ"},
                )
            )
        if len(visuals) < 3:
            visuals.append(
                VisualSpec(
                    kind=VisualKind.FLUX_PHOTO,
                    title=_clean_card_line(clean_takeaways[2] if len(clean_takeaways) > 2 else "Главное правило без воды", 52),
                    subtitle="Проверяйте факты и сохраняйте рабочие шаблоны",
                    badge=BRAND_NAME,
                    flux_scene="",
                    theme=ThemeMode.DARK,
                    width=1280,
                    height=720,
                    extra={"pill": "ВЫВОД"},
                )
            )
        visuals = [
            spec.model_copy(update={"badge": BRAND_NAME, "width": 1280, "height": 720})
            for spec in visuals[:3]
        ]

    elif channel == ChannelType.TELEGRAM:
        if post_format == "text":
            return []
        # For photo posts in Telegram, use a rich editorial illustration (FLUX.2 / Leonardo), NOT a robotic dark HTML card
        visuals = [
            VisualSpec(
                kind=VisualKind.FLUX_PHOTO,
                title=_clean_card_line(title, 70),
                subtitle="",
                badge=BRAND_NAME,
                flux_scene=image_prompt,
                theme=ThemeMode.LIGHT,
                width=1280,
                height=720,
            )
        ]

    elif channel == ChannelType.VK:
        flux_items = [v for v in visuals if v.kind in (VisualKind.FLUX_PHOTO, VisualKind.DZEN_COVER)][:1]
        if not flux_items:
            flux_items = [
                VisualSpec(
                    kind=VisualKind.FLUX_PHOTO,
                    title=_clean_card_line(title, 70),
                    badge=BRAND_NAME,
                    flux_scene=image_prompt,
                    theme=ThemeMode.LIGHT,
                    width=1080,
                    height=1080,
                )
            ]
        else:
            flux_items[0] = flux_items[0].model_copy(
                update={
                    "kind": VisualKind.FLUX_PHOTO,
                    "flux_scene": flux_items[0].flux_scene or image_prompt,
                    "width": 1080,
                    "height": 1080,
                }
            )

        if post_format == "single_image":
            return flux_items

        carousel_items = [v for v in visuals if v.kind == VisualKind.VK_CAROUSEL][:3]
        if not carousel_items:
            carousel_items = [
                VisualSpec(
                    kind=VisualKind.VK_CAROUSEL,
                    title=_clean_card_line(title, 64),
                    subtitle="Главное за 30 секунд",
                    bullets=clean_takeaways[:3]
                    or [
                        "Конкретный рабочий сценарий без воды",
                        "Честные плюсы и реальные ограничения",
                        "Готовый шаблон, который работает с первого раза",
                    ],
                    theme=ThemeMode.LIGHT,
                    width=1080,
                    height=1080,
                ),
                VisualSpec(
                    kind=VisualKind.VK_CAROUSEL,
                    title="Полный разбор и промпт",
                    subtitle="Где забрать материалы по этой теме",
                    bullets=[
                        "Готовый промпт в 1 клик и разборы — Telegram @neuro_tech2026",
                        "Полная статья с примерами — Дзен dzen.ru/neuro_hacks_ai",
                    ],
                    footer_cta=f"Telegram: {TELEGRAM_CHANNEL}",
                    theme=ThemeMode.DARK,
                    width=1080,
                    height=1080,
                ),
            ]
        total = len(carousel_items)
        normalized_cards = []
        for idx, card in enumerate(carousel_items, start=1):
            bullets_or_steps = card.bullets or card.steps
            updates: dict[str, Any] = {
                "kind": VisualKind.VK_CAROUSEL,
                "badge": BRAND_NAME,
                "slide_index": idx,
                "slide_total": total,
                "width": 1080,
                "height": 1080,
                "theme": ThemeMode.LIGHT if idx % 2 == 1 else ThemeMode.DARK,
            }
            if not bullets_or_steps and not card.code_snippet:
                updates["bullets"] = clean_takeaways[:3] or ["Ключевые выводы и практика по теме"]
            normalized_cards.append(card.model_copy(update=updates))
        visuals = [*flux_items, *normalized_cards][:4]

    return visuals


def _build_draft_from_payload(
    payload: dict[str, Any],
    *,
    channel: ChannelType,
    scout_item: ScoutItem,
    model_used: str,
    post_format: str = "photo",
    dzen_article_url: str = "",
) -> EditorialDraft:
    title = str(payload.get("title") or scout_item.title).strip()
    body = _sanitize_bot_links(
        str(payload.get("body") or payload.get("content") or payload.get("formatted_text") or "").strip()
    )
    tags = [str(t).strip().lstrip("#") for t in (payload.get("tags") or []) if str(t).strip()]
    takeaways = [_clean_card_line(str(x), 96) for x in (payload.get("takeaways") or []) if str(x).strip()][:5]
    ready_prompt = _extract_ready_prompt(body, str(payload.get("ready_prompt") or ""))
    image_prompt = str(
        payload.get("image_prompt")
        or "Warm editorial magazine illustration in modern risograph and textured paper style, symbolic brass compass organizing scattered translucent paper cards into clean geometric layers on warm cream background, muted terracotta and deep slate blue accents, crisp natural studio daylight, zero text, no words, no letters"
    ).strip()

    visuals = _normalize_visuals(
        payload.get("visuals"),
        channel,
        title,
        body,
        takeaways=takeaways,
        image_prompt=image_prompt,
        post_format=post_format,
    )
    if channel == ChannelType.DZEN:
        body = sanitize_dzen_markdown_links(body)
        body = _ensure_dzen_visual_markers(body, inline_count=max(0, len(visuals) - 1))
    elif channel == ChannelType.TELEGRAM:
        # Convert any accidental **bold** Markdown into clean Telegram <b>bold</b>
        body = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", body)
    elif channel == ChannelType.VK:
        # Strip any accidental **bold** Markdown stars in VK plain text
        body = re.sub(r"\*\*(.+?)\*\*", r"\1", body)

    resolved_dzen_url = dzen_article_url.strip() or DZEN_URL
    if channel == ChannelType.TELEGRAM:
        if dzen_article_url.strip():
            cta = f'📖 <a href="{resolved_dzen_url}">Полный разбор этой темы в Дзене</a> · <a href="{TELEGRAM_URL}">{BRAND_NAME}</a>'
        else:
            cta = f'📖 <a href="{DZEN_URL}">Разборы в Дзене</a> · <a href="{VK_URL}">ВК</a> · <a href="{TELEGRAM_URL}">{BRAND_NAME}</a>'
        max_len = TELEGRAM_TEXT_MAX_LEN if post_format == "text" else TELEGRAM_CAPTION_MAX_LEN
        # Do not append noisy external RSS URL when we already link directly to our own Dzen article
        source_for_tg = "" if dzen_article_url.strip() else scout_item.url
        assembled = assemble_telegram_caption(body, source_url=source_for_tg, cta_html=cta, max_len=max_len)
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
        dzen_article_url=dzen_article_url.strip(),
        rubric=scout_item.rubric or "tool_review",
        post_format=post_format,
        topic_key=compute_topic_key(title, scout_item.keywords or tags),
        keywords=list(dict.fromkeys([*(scout_item.keywords or []), *tags]))[:10],
        image_prompt=image_prompt,
        visuals=visuals,
        poll_question=poll_question,
        poll_options=poll_options,
        ready_prompt=ready_prompt,
        takeaways=takeaways,
        model_used=model_used,
    )


class EditorialPipeline:
    """Orchestrates Human First-Person Editor -> Strict Critic -> Validator with hard stop-gate."""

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

        is_dup, dup_reason = self.topic_memory.is_duplicate(
            candidate_url="",
            candidate_title=draft.title,
            keywords=draft.keywords,
            exclude_channels=exclude_memory_channels,
        )
        if is_dup:
            notes.append(f"Повтор недавней темы из памяти ({dup_reason}). Нужен другой угол.")

        if not use_llm_critic:
            return len(notes) == 0, notes

        critic_sys = (
            f"Ты — беспощадный шеф-редактор и фактчекер личного блога «{BRAND_NAME}».\n"
            "Твоя задача — НЕ пропустить в эфир скучный, «нейросетевой» или рефератный текст. Проверь по 5 критериям:\n"
            "1. Голос живого человека: текст написан от первого лица, читается живо, есть конкретика и честное ограничение/минус (а НЕ безликий пересказ пресс-релиза).\n"
            "2. Понятно широкой аудитории: нет неуместного программистского жаргона (MCP/SDK/TUI/self-hosted/GitHub) без простого объяснения.\n"
            "3. Качество промпта и фактов: нет выдуманных процентов/релизов, промпт реально полезный и детальный (не 5 общих слов).\n"
            "4. Нет рефератных подзаголовков («Введение», «Вывод», «Заключение») и штампов («мощный инструмент», «раскрыть потенциал»).\n"
            "5. Нет дешёвого байта на комментарии в конце («А что вы думаете? Пишите в комментариях»).\n"
            'Верни строго JSON: {"approved": true/false, "issues": ["..."]}.'
        )
        critic_user = json.dumps(
            {
                "channel": draft.channel.value,
                "post_format": draft.post_format,
                "scout_facts": scout_item.facts,
                "scout_excerpt": (scout_item.full_text or scout_item.summary)[:1500],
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
        post_format: str | None = None,
        dzen_article_url: str = "",
        use_llm_critic: bool = True,
        strict_length: bool = True,
        raise_on_failure: bool = True,
        exclude_memory_channels: Iterable[str] | None = None,
    ) -> EditorialDraft:
        """Generate, human-voice check, validate, and revise a channel draft (strict stop-gate when raise_on_failure=True)."""
        rubric = scout_item.rubric or "tool_review"
        rubric_cfg = WEEKLY_RUBRICS.get(rubric, WEEKLY_RUBRICS["tool_review"])
        resolved_format = post_format or (
            rubric_cfg["tg_format"]
            if channel == ChannelType.TELEGRAM
            else rubric_cfg["vk_format"]
            if channel == ChannelType.VK
            else "article"
        )

        system_prompt = _build_editor_system_prompt(
            channel,
            rubric=rubric,
            post_format=resolved_format,
            dzen_article_url=dzen_article_url,
        )
        recent_titles = self.topic_memory.recent_titles(limit=15, exclude_channels=exclude_memory_channels)

        feedback_history: list[str] = []
        last_draft: EditorialDraft | None = None
        last_issues: list[str] = []

        for attempt in range(self.max_revisions + 1):
            user_payload = {
                "rubric": rubric_cfg["label"],
                "topic_title": scout_item.title,
                "source_url": scout_item.url,
                "source_name": scout_item.source,
                "dzen_article_url": dzen_article_url,
                "summary": scout_item.summary,
                "full_source_text": (scout_item.full_text or "")[:3600],
                "verified_facts": scout_item.facts,
                "keywords": scout_item.keywords,
                "avoid_recent_titles": recent_titles,
                "revision_feedback": feedback_history,
            }
            user_prompt = (
                "Напиши живой авторский материал от первого лица на основе этих материалов "
                "(переосмысли для широкой аудитории, без рефератности и воды):\n"
                + json.dumps(user_payload, ensure_ascii=False, indent=2)
            )
            raw_output, model_used = call_with_model_cascade(system_prompt, user_prompt, llm_fn=self.llm_fn)
            try:
                payload = _parse_json_payload(raw_output)
            except ValueError as exc:
                feedback_history.append(f"Попытка {attempt + 1}: невалидный JSON ({exc}). Верни строго один JSON-объект.")
                last_issues = [f"invalid_json:{exc}"]
                continue

            draft = _build_draft_from_payload(
                payload,
                channel=channel,
                scout_item=scout_item,
                model_used=model_used,
                post_format=resolved_format,
                dzen_article_url=dzen_article_url,
            )

            val = validate_draft(draft, strict_length=strict_length, sanitize=True)
            draft = draft.model_copy(update={"assembled_text": val.sanitized_text})

            critic_ok, critic_notes = self._run_critic(
                draft,
                scout_item,
                recent_titles,
                use_llm_critic=use_llm_critic,
                exclude_memory_channels=exclude_memory_channels,
            )
            all_issues = [*val.violations, *critic_notes]
            draft = draft.model_copy(update={"critic_notes": all_issues})
            last_draft = draft
            last_issues = all_issues

            if val.ok and critic_ok:
                return draft

            feedback_history.append(
                f"Ревизия {attempt + 1} — исправь ВСЕ замечания: " + "; ".join(all_issues)
            )
            logger.info("Editorial revision %d needed for %s: %s", attempt + 1, channel.value, all_issues)

        if raise_on_failure or last_draft is None:
            raise EditorialError(
                f"Стоп-кран качества для {channel.value} после {self.max_revisions + 1} попыток: {last_issues}"
            )
        return last_draft
