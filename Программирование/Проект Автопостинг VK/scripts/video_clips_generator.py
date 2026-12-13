import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

from google import genai
from google.genai import types
from pydantic import BaseModel

import config
from neuro_core.models import ThemeMode, VideoScript, VideoSlide
from neuro_core.validator import check_no_closing_question
from neuro_core.video_engine import build_default_video_script, render_vertical_video


class VKClipScript(BaseModel):
    title: str
    hook_first_5_sec: str
    voiceover_script: str
    visual_cues: list[str]
    call_to_action: str
    vertical_image_prompt: str
    tags: list[str]


SYSTEM_INSTRUCTION_CLIPS = """Ты — редактор коротких вертикальных видео 9:16 (VK Клипы и Дзен Ролики) канала «НейроСети 2026».
Текущий год — СТРОГО 2026.

Правила сценария на 15–30 секунд:
1. HOOK (0–4 сек): Чёткий практический тезис — какую задачу решает инструмент или промпт (без кликбейта и фраз «забанят через неделю»).
2. ПАЙПЛАЙН (4–20 сек): Конкретные шаги и пример рабочего промпта.
3. ФИНАЛ (20–25 сек): Приглашение забрать готовые шаблоны в Telegram @neuro_tech2026. СТРОГО БЕЗ ВОПРОСОВ В КОНЦЕ.
4. ИЛЛЮСТРАЦИЯ: Позитивное описание студийной/архитектурной сцены на английском (без 3d render, без неона, без роботов и без негативных префиксов).
"""


def _sanitize_no_question(text: str) -> str:
    cleaned = (text or "").strip()
    if "?" in cleaned:
        cleaned = cleaned.replace("?", ".")
    return cleaned


def generate_vk_clip_script(
    topic_or_news: str,
    *,
    points: Optional[list[str]] = None,
    prompt_snippet: str = "",
) -> dict[str, Any]:
    """
    Генерирует сценарий VK Клипа (совместимый словарь + структура VideoScript для video_engine).
    При наличии GEMINI_API_KEY использует Gemini, иначе — детерминированный шаблон neuro_core.
    """
    if config.GEMINI_API_KEY:
        try:
            client = genai.Client(api_key=config.GEMINI_API_KEY)
            prompt = f"Создай практический сценарий VK Клипа 9:16 на тему: {topic_or_news}"
            print(f"🎬 Редакция VK Клипов готовит сценарий для: '{topic_or_news}'...")
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_INSTRUCTION_CLIPS,
                    response_mime_type="application/json",
                    response_schema=VKClipScript,
                    temperature=0.6,
                ),
            )
            clip_json = json.loads(response.text)
            clip_json["call_to_action"] = _sanitize_no_question(clip_json.get("call_to_action", ""))
            clip_json["voiceover_script"] = _sanitize_no_question(clip_json.get("voiceover_script", ""))
            if not check_no_closing_question(clip_json["voiceover_script"]):
                print(f"✅ Сценарий VK Клипа '{clip_json['title']}' готов!")
                return clip_json
        except Exception as exc:
            print(f"⚠️ Gemini для сценария клипа недоступен ({exc}); используем шаблон neuro_core.")

    fallback_script = build_default_video_script(
        title=topic_or_news[:72],
        points=points or [
            "Подготовьте контекст и ограничения задачи",
            "Примените проверенный промпт-шаблон",
            "Проверьте результат по критериям качества",
        ],
        prompt_snippet=prompt_snippet,
        channel="vk",
    )
    return {
        "title": fallback_script.title,
        "hook_first_5_sec": fallback_script.slides[0].narration,
        "voiceover_script": " ".join(s.narration for s in fallback_script.slides),
        "visual_cues": [f"Кадр {s.index}: {s.headline}" for s in fallback_script.slides],
        "call_to_action": fallback_script.cta_line,
        "vertical_image_prompt": "Minimalist studio workspace in natural daylight, aluminum laptop, editorial photography",
        "tags": ["vkклипы", "нейросети", "автоматизация", "промпты"],
    }


def clip_dict_to_video_script(
    clip_data: dict[str, Any],
    *,
    prompt_snippet: str = "",
) -> VideoScript:
    """Преобразует словарь сценария клипа в VideoScript для neuro_core.video_engine."""
    title = str(clip_data.get("title") or "НейроСети 2026").strip()
    cues = [str(c).strip() for c in (clip_data.get("visual_cues") or []) if str(c).strip()]
    hook = _sanitize_no_question(str(clip_data.get("hook_first_5_sec") or title))
    voice = _sanitize_no_question(str(clip_data.get("voiceover_script") or ""))
    cta = _sanitize_no_question(
        str(clip_data.get("call_to_action") or "Полная база промптов — в Telegram @neuro_tech2026")
    )

    body_points = [re.sub(r"^Кадр\s*\d+:\s*", "", c) for c in cues[:3]]
    if not body_points:
        return build_default_video_script(title=title, points=[], prompt_snippet=prompt_snippet, channel="vk")

    slides = [
        VideoSlide(
            index=1,
            kicker="НЕЙРОСЕТИ 2026 • РАЗБОР",
            headline=title[:72],
            body_points=body_points[:2],
            narration=hook,
            duration_sec=4.5,
        ),
        VideoSlide(
            index=2,
            kicker="ШАГ 1–2 • ПРАКТИКА",
            headline="Рабочий пайплайн",
            body_points=body_points[:3],
            narration=voice[:260] or f"Разбираем рабочий сценарий: {body_points[0]}.",
            duration_sec=6.0,
        ),
        VideoSlide(
            index=3,
            kicker="ГОТОВЫЙ ПРОМПТ",
            headline="Шаблон для запуска",
            body_points=["Скопируйте структуру и подставьте свои параметры"],
            code_snippet=prompt_snippet or "Роль: инженер автоматизации.\nЗадача: разбей процесс на 3 шага с проверкой результата.",
            narration="Используйте готовый шаблон промпта для ежедневных задач.",
            duration_sec=5.0,
        ),
        VideoSlide(
            index=4,
            kicker="НЕЙРОСЕТИ 2026",
            headline="Промпты и гайды",
            body_points=["Регулярные разборы без воды", "Боты и шаблоны в Telegram @neuro_tech2026"],
            narration=cta,
            duration_sec=4.5,
        ),
    ]
    return VideoScript(
        title=title,
        channel="vk",
        slides=slides,
        cta_line=cta,
        total_duration_sec=sum(s.duration_sec for s in slides),
    )


def generate_vk_clip_video(
    topic_or_news: str,
    *,
    output_mp4: Optional[Path] = None,
    points: Optional[list[str]] = None,
    prompt_snippet: str = "",
    theme: ThemeMode = ThemeMode.DARK,
    offline_tts: bool = False,
) -> dict[str, Any]:
    """
    Генерирует полноценный вертикальный ролик 9:16 (1080x1920 H.264/AAC MP4)
    через neuro_core.video_engine (Playwright кадры + Edge-TTS + FFmpeg).
    """
    clip_data = generate_vk_clip_script(
        topic_or_news,
        points=points,
        prompt_snippet=prompt_snippet,
    )
    script = clip_dict_to_video_script(clip_data, prompt_snippet=prompt_snippet)

    ts = time.strftime("%Y%m%d_%H%M%S")
    target_mp4 = Path(output_mp4) if output_mp4 else (config.VIDEO_DIR / f"vk_clip_{ts}.mp4")
    render_info = render_vertical_video(
        script,
        target_mp4,
        theme=theme,
        offline_tts=offline_tts,
    )
    return {
        "title": clip_data["title"],
        "tags": clip_data.get("tags") or ["vkклипы", "нейросети", "промпты"],
        "script": clip_data,
        **render_info,
    }


if __name__ == "__main__":
    result = generate_vk_clip_video(
        "Автоматизация отчётов с помощью ИИ-агентов и Python",
        offline_tts=True,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
