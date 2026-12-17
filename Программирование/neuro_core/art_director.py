"""Hybrid Art Director: Cloudflare Workers AI FLUX.1 + Linear/Vercel HTML cards + Vision Gate."""

from __future__ import annotations

import base64
import logging
import re
from pathlib import Path
from typing import Any

import requests

from neuro_core.config_shared import BANNED_PROMPT_TOKENS, BRAND_NAME, get_env, get_gemini_image_model_cascade
from neuro_core.design_system import render_visual_spec
from neuro_core.models import EditorialDraft, ThemeMode, VisualKind, VisualSpec
from neuro_core.vision_gate import VisionCallable, verify_visual

logger = logging.getLogger(__name__)

_DEFAULT_STUDIO_SCENES: tuple[str, ...] = (
    "Minimalist Scandinavian engineering studio desk, brushed aluminum laptop displaying clean structured workflow diagram, printed notebook and ceramic coffee cup, soft natural window daylight, documentary editorial photography on 35mm lens, shallow depth of field",
    "Modern architectural office workspace in graphite and warm oak tones, dual monitor setup with crisp dark-mode code editor, mechanical keyboard, natural afternoon light, editorial photography",
    "Clean industrial product design desk, matte black tablet with architectural grid sketch, silver stylus, linen hardcover notebook, soft diffused studio daylight, sharp focus",
)


def build_clean_flux_prompt(scene_or_topic: str, variation: int = 0) -> str:
    """Construct a strictly positive 16:9 editorial photography prompt without Avoid:/banned tokens."""
    raw = (scene_or_topic or "").strip()
    # Strip any legacy 'Avoid: ...' or 'no X' clauses if passed from older prompts
    raw = re.split(r"\bavoid\s*:", raw, flags=re.IGNORECASE)[0]
    raw = re.sub(r"\bno\s+(?:3d(?:\s+render)?|cgi|neon|robots?|cyberpunk|text|holograms?)\b,?", "", raw, flags=re.IGNORECASE)
    for token in BANNED_PROMPT_TOKENS:
        raw = re.sub(re.escape(token), "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s{2,}", " ", raw).strip(" ,.;:-")

    fallback_scene = _DEFAULT_STUDIO_SCENES[variation % len(_DEFAULT_STUDIO_SCENES)]
    if len(raw) < 20 or not re.search(r"[a-zA-Z]{4,}", raw):
        return fallback_scene

    if "photography" not in raw.lower() and "photo" not in raw.lower():
        raw = f"{raw}, documentary editorial photography, natural window daylight, clean architectural composition, sharp focus"
    return raw


def _clip_words(text: str, max_len: int) -> str:
    """Truncate text cleanly at a word boundary without ever cutting a word mid-way."""
    clean = " ".join((text or "").split()).strip()
    if len(clean) <= max_len:
        return clean
    clipped = clean[:max_len].rstrip(" ,.;:—-")
    if " " in clipped:
        candidate = clipped.rsplit(" ", 1)[0].rstrip(" ,.;:—-")
        if len(candidate) >= max(10, max_len // 3):
            return candidate
    return clipped


def _generate_cf_flux(
    prompt: str,
    output_path: Path,
    session: Any,
    timeout: int = 45,
    target_size: tuple[int, int] = (1280, 720),
) -> Path:
    cf_account = get_env("CF_ACCOUNT_ID", "CLOUDFLARE_ACCOUNT_ID")
    cf_token = get_env("CF_API_TOKEN", "CLOUDFLARE_API_TOKEN")
    if not cf_account or not cf_token:
        raise RuntimeError("CF_ACCOUNT_ID / CF_API_TOKEN not configured")

    url = f"https://api.cloudflare.com/client/v4/accounts/{cf_account}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    headers = {"Authorization": f"Bearer {cf_token}", "Content-Type": "application/json"}
    # Cloudflare flux-1-schnell rejects explicit width/height with HTTP 400; resize/crop cleanly via Pillow
    payload = {"prompt": prompt, "steps": 4}
    resp = session.post(url, headers=headers, json=payload, timeout=timeout)
    resp.raise_for_status()

    ctype = (resp.headers.get("Content-Type") or "").lower()
    if "application/json" in ctype:
        data = resp.json()
        b64 = (data.get("result") or {}).get("image")
        if not b64:
            raise RuntimeError(f"Cloudflare FLUX JSON lacked image payload: {str(data)[:200]}")
        img_bytes = base64.b64decode(b64)
    else:
        img_bytes = resp.content

    if len(img_bytes) < 5000:
        raise RuntimeError("Cloudflare FLUX returned empty/undersized bytes")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from io import BytesIO
        from PIL import Image, ImageOps

        with Image.open(BytesIO(img_bytes)) as im:
            fitted = ImageOps.fit(im.convert("RGB"), target_size, method=Image.Resampling.LANCZOS)
            fitted.save(output_path, format="PNG")
    except Exception:
        output_path.write_bytes(img_bytes)
    return output_path


def _generate_hf_flux(prompt: str, output_path: Path, session: Any, timeout: int = 60) -> Path:
    hf_token = get_env("HF_TOKEN", "HUGGINGFACE_TOKEN")
    if not hf_token:
        raise RuntimeError("HF_TOKEN not configured")

    url = "https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell"
    headers = {"Authorization": f"Bearer {hf_token}", "Content-Type": "application/json"}
    resp = session.post(url, headers=headers, json={"inputs": prompt}, timeout=timeout)
    resp.raise_for_status()
    if len(resp.content) < 5000:
        raise RuntimeError("HF FLUX returned undersized image")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(resp.content)
    return output_path


def _generate_gemini_image(prompt: str, output_path: Path) -> Path:
    api_key = get_env("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not configured")
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=45_000))
    last_exc: Exception | None = None

    for model in get_gemini_image_model_cascade():
        # Try native generate_content (IMAGE modality) and generate_images APIs across the live cascade
        try:
            resp = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(response_modalities=["IMAGE"]),
            )
            for candidate in getattr(resp, "candidates", None) or []:
                content = getattr(candidate, "content", None)
                for part in getattr(content, "parts", None) or []:
                    inline = getattr(part, "inline_data", None)
                    data = getattr(inline, "data", None) if inline is not None else None
                    if data:
                        img_bytes = base64.b64decode(data) if isinstance(data, str) else bytes(data)
                        if len(img_bytes) >= 5000:
                            output_path.parent.mkdir(parents=True, exist_ok=True)
                            output_path.write_bytes(img_bytes)
                            return output_path
        except Exception as exc:
            last_exc = exc

        try:
            resp = client.models.generate_images(
                model=model,
                prompt=prompt,
                config=types.GenerateImagesConfig(number_of_images=1, aspect_ratio="16:9"),
            )
            images = getattr(resp, "generated_images", None) or []
            if images:
                img_bytes = images[0].image.image_bytes
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_bytes(img_bytes)
                return output_path
        except Exception as exc:
            last_exc = exc

    raise RuntimeError(f"Gemini image cascade failed: {last_exc}")


class ArtDirector:
    """Orchestrates clean FLUX 16:9 photos, HTML/CSS editorial cards, and Vision Gate retries."""

    def __init__(
        self,
        http_session: Any | None = None,
        vision_fn: VisionCallable | None = None,
        max_retries: int = 2,
    ) -> None:
        self.session = http_session or requests.Session()
        self.vision_fn = vision_fn
        self.max_retries = max_retries

    def generate_16x9_cover(
        self,
        prompt: str,
        output_path: Path | str,
        *,
        title_fallback: str = BRAND_NAME,
        subtitle_fallback: str = "Практика ИИ и автоматизации",
        use_remote_apis: bool = True,
        require_vision_llm: bool = False,
        target_size: tuple[int, int] = (1280, 720),
    ) -> tuple[Path, str]:
        """Generate editorial cover/illustration via FLUX fallback chain with Vision Gate QA."""
        out = Path(output_path)
        for attempt in range(self.max_retries + 1):
            clean_prompt = build_clean_flux_prompt(prompt, variation=attempt)
            if use_remote_apis:
                generators = [
                    (
                        "cloudflare-flux",
                        lambda p=clean_prompt: _generate_cf_flux(p, out, self.session, target_size=target_size),
                    ),
                    ("huggingface-flux", lambda p=clean_prompt: _generate_hf_flux(p, out, self.session)),
                    ("gemini-imagen", lambda p=clean_prompt: _generate_gemini_image(p, out)),
                ]
                for backend_name, fn in generators:
                    try:
                        fn()
                        verdict = verify_visual(
                            out,
                            context=f"Editorial illustration for: {title_fallback}",
                            vision_fn=self.vision_fn,
                            require_llm=require_vision_llm,
                        )
                        if verdict.passed:
                            return out, backend_name
                        logger.warning("Vision Gate rejected %s output (%s): %s", backend_name, out, verdict.issues)
                    except Exception as exc:
                        logger.info("Backend %s unavailable/failed on attempt %d: %s", backend_name, attempt + 1, exc)

        # Deterministic clean HTML/CSS fallback (never fails, never watermarks, never cuts words mid-way)
        safe_title = _clip_words(title_fallback or BRAND_NAME, 78) or BRAND_NAME
        safe_sub = _clip_words(subtitle_fallback or "Практика ИИ и автоматизации", 96)
        fallback_spec = VisualSpec(
            kind=VisualKind.DZEN_COVER,
            title=safe_title,
            subtitle=safe_sub,
            theme=ThemeMode.DARK,
            width=target_size[0],
            height=target_size[1],
        )
        render_visual_spec(fallback_spec, out)
        verdict = verify_visual(
            out,
            context=f"Editorial HTML cover fallback: {safe_title}",
            vision_fn=self.vision_fn,
            require_llm=require_vision_llm,
        )
        if not verdict.passed:
            raise RuntimeError(f"Fallback cover rejected by Vision Gate: {verdict.issues}")
        return out, "design-system-fallback"

    def render_card(
        self,
        spec: VisualSpec,
        output_path: Path | str,
        *,
        require_vision_llm: bool = False,
    ) -> Path:
        """Render a VisualSpec HTML card/diagram/slide and validate it with Vision Gate."""
        out = Path(output_path)
        last_issues: list[str] = []
        spec = spec.model_copy(
            update={
                "title": _clip_words(spec.title or BRAND_NAME, 76) or BRAND_NAME,
                "subtitle": _clip_words(spec.subtitle or "", 110),
            }
        )
        for attempt in range(self.max_retries + 1):
            render_visual_spec(spec, out)
            verdict = verify_visual(
                out,
                context=f"{spec.kind.value}: {spec.title}",
                vision_fn=self.vision_fn,
                require_llm=require_vision_llm,
            )
            if verdict.passed:
                return out
            last_issues = verdict.issues
            logger.warning("Vision Gate rejected card %s (attempt %d): %s", out.name, attempt + 1, last_issues)
            # Flip theme and trim cleanly at word boundaries on retry
            spec = spec.model_copy(
                update={
                    "theme": ThemeMode.LIGHT if spec.theme == ThemeMode.DARK else ThemeMode.DARK,
                    "title": _clip_words(spec.title, 58) or BRAND_NAME,
                    "subtitle": _clip_words(spec.subtitle, 84),
                }
            )
        raise RuntimeError(f"Card {out} rejected by Vision Gate after retries: {last_issues}")

    def generate_visuals_for_draft(
        self,
        draft: EditorialDraft,
        output_dir: Path | str,
        *,
        use_remote_apis: bool = True,
        require_vision_llm: bool = False,
    ) -> list[Path]:
        """Generate and Vision-verify all visuals required by an EditorialDraft."""
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        generated: list[Path] = []

        for idx, spec in enumerate(draft.visuals, start=1):
            filename = f"{draft.channel.value}_visual_{idx}.png"
            target = out_dir / filename
            target_size = (spec.width or 1280, spec.height or 720)
            if spec.kind in (VisualKind.FLUX_PHOTO, VisualKind.DZEN_COVER) and use_remote_apis:
                path, _backend = self.generate_16x9_cover(
                    spec.flux_scene or draft.image_prompt,
                    target,
                    title_fallback=_clip_words(spec.title or draft.title, 76),
                    subtitle_fallback=_clip_words(spec.subtitle or "Практический разбор", 92),
                    use_remote_apis=use_remote_apis,
                    require_vision_llm=require_vision_llm,
                    target_size=target_size,
                )
                generated.append(path)
            else:
                try:
                    path = self.render_card(spec, target, require_vision_llm=require_vision_llm)
                    generated.append(path)
                except RuntimeError as exc:
                    if require_vision_llm:
                        raise
                    logger.warning(
                        "Card %s failed Vision Gate (%s); rendering clean title-safe fallback so article keeps visuals.",
                        target.name,
                        exc,
                    )
                    safe_spec = spec.model_copy(
                        update={
                            "title": _clip_words(draft.title, 54) or BRAND_NAME,
                            "subtitle": "Практический разбор и рабочие шаги",
                        }
                    )
                    render_visual_spec(safe_spec, target)
                    generated.append(target)

        return generated
