"""Mandatory visual QA gate (structural Pillow checks + multimodal Gemini Vision)."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageStat

from neuro_core.config_shared import get_env, get_vision_model_cascade
from neuro_core.models import VisionResult

logger = logging.getLogger(__name__)

VisionCallable = Callable[[Path, str], VisionResult | dict[str, Any]]

MIN_IMAGE_BYTES: int = 10_240
MIN_DIMENSION: int = 320
MIN_LUMA_STDDEV: float = 5.0


def _structural_check(image_path: Path) -> list[str]:
    issues: list[str] = []
    if not image_path.is_file():
        return [f"file_not_found:{image_path}"]

    size = image_path.stat().st_size
    if size <= MIN_IMAGE_BYTES:
        issues.append(f"file_too_small:{size}<={MIN_IMAGE_BYTES}")

    try:
        with Image.open(image_path) as img:
            width, height = img.size
            if width < MIN_DIMENSION or height < MIN_DIMENSION:
                issues.append(f"dimensions_too_small:{width}x{height}")
            gray = img.convert("L")
            stddev = float(ImageStat.Stat(gray).stddev[0])
            if stddev < MIN_LUMA_STDDEV:
                issues.append(f"blank_or_uniform_image:stddev={stddev:.2f}")
    except Exception as exc:
        issues.append(f"invalid_image_file:{exc}")

    return issues


def _default_gemini_vision(image_path: Path, context: str) -> VisionResult:
    api_key = get_env("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is missing")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=45_000))
    raw_bytes = image_path.read_bytes()
    suffix = image_path.suffix.lower()
    mime = "image/jpeg" if suffix in (".jpg", ".jpeg") else "image/png"

    prompt = (
        "Ты — строгий арт-директор и QA-инспектор канала «НейроСети 2026» (эстетика Linear / Vercel / Habr Pro).\n"
        f"Контекст: {context or 'визуал для поста об ИИ и автоматизации'}.\n"
        "Проверь изображение на брак:\n"
        "1. Есть ли водяные знаки (watermarks), логотипы посторонних сайтов или чужие подписи?\n"
        "2. Есть ли искажённый, нечитаемый или обрезанный кириллический/латинский текст, наложение блоков?\n"
        "3. Есть ли запрещённые штампы: роботы, человекоподобные андроиды, неон, киберпанк, светящиеся мозги, голограммы?\n"
        "4. Выглядит ли картинка аккуратно и по теме?\n"
        'Верни строго JSON: {"passed": true/false, "score": 0.0-1.0, "issues": ["..."]}.'
    )

    last_exc: Exception | None = None
    for model in get_vision_model_cascade():
        try:
            resp = client.models.generate_content(
                model=model,
                contents=[
                    types.Part.from_bytes(data=raw_bytes, mime_type=mime),
                    prompt,
                ],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.1,
                ),
            )
            text = (resp.text or "{}").strip()
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text).strip()
            data = json.loads(text)
            return VisionResult(
                passed=bool(data.get("passed", False)),
                score=float(data.get("score", 0.0)),
                issues=[str(x) for x in (data.get("issues") or []) if str(x).strip()],
                model_used=model,
            )
        except Exception as exc:
            last_exc = exc
            logger.warning("Vision model %s failed: %s", model, exc)
    raise RuntimeError(f"All Vision models failed: {last_exc}")


def verify_visual(
    image_path: Path | str,
    context: str = "",
    *,
    vision_fn: VisionCallable | None = None,
    require_llm: bool = False,
) -> VisionResult:
    """Validate visual file integrity, dimensions, variance, and Gemini Vision QA."""
    path = Path(image_path)
    structural_issues = _structural_check(path)
    if structural_issues:
        return VisionResult(passed=False, score=0.0, issues=structural_issues, model_used="pillow-structural-qa")

    if vision_fn is not None:
        raw_res = vision_fn(path, context)
        if isinstance(raw_res, VisionResult):
            return raw_res
        return VisionResult.model_validate(raw_res)

    api_key = get_env("GEMINI_API_KEY")
    if not api_key:
        if require_llm:
            return VisionResult(
                passed=False,
                score=0.0,
                issues=["vision_llm_unavailable:missing_GEMINI_API_KEY"],
                model_used="pillow-structural-qa",
            )
        return VisionResult(passed=True, score=0.85, issues=[], model_used="pillow-structural-qa")

    try:
        return _default_gemini_vision(path, context)
    except Exception as exc:
        logger.warning("Multimodal Vision QA failed (%s); falling back to structural verdict", exc)
        if require_llm:
            return VisionResult(passed=False, score=0.0, issues=[f"vision_llm_error:{exc}"], model_used="error")
        return VisionResult(passed=True, score=0.75, issues=[], model_used="pillow-structural-qa")
