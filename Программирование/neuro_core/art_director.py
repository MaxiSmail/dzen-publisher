"""Live Thumbnail Art Director: Vivid FLUX.2 Dev / Leonardo Lucid Origin Scenes + Bold Short Thesis Overlays."""

from __future__ import annotations

import base64
import logging
import re
from pathlib import Path
from typing import Any

import requests

from neuro_core.config_shared import (
    BANNED_PROMPT_TOKENS,
    BRAND_NAME,
    CLOUDFLARE_IMAGE_MODELS,
    get_env,
    get_gemini_image_model_cascade,
)
from neuro_core.design_system import build_visual_thumbnail_html, render_html_to_image, render_visual_spec
from neuro_core.models import EditorialDraft, ThemeMode, VisualKind, VisualSpec
from neuro_core.vision_gate import VisionCallable, verify_visual

logger = logging.getLogger(__name__)

# Vivid, lively photographic & cinematic scenes (never flat boring charts, never laptop+coffee clichés)
_DEFAULT_VIVID_SCENES: tuple[str, ...] = (
    "Cinematic sunlit editorial photography, vibrant warm amber sunlight streaming across a clean modern creative workspace table with a gleaming brass compass and translucent frosted glass prism casting colorful light reflections, rich depth of field, lively atmospheric mood, zero text, no letters, no words",
    "Vivid modern magazine photography, dynamic macro close-up of warm glowing paper origami birds lifting off a deep slate-blue desk into golden morning sunbeams, tactile paper texture, shallow depth of field, energetic clean composition, zero text, no words",
    "Lively studio editorial photography, crystal hourglass filled with glowing golden sand standing beside crisp terracotta and cream architectural blocks under dramatic natural window light, rich shadows, vibrant clean aesthetic, zero text, no letters",
)


def build_clean_flux_prompt(scene_or_topic: str, variation: int = 0) -> str:
    """Construct a vivid, lively visual scene prompt suited for thumbnail composition (zero text inside AI art)."""
    raw = (scene_or_topic or "").strip()
    raw = re.split(r"\bavoid\s*:", raw, flags=re.IGNORECASE)[0]
    raw = re.sub(
        r"\bno\s+(?:3d(?:\s+render)?|cgi|neon|robots?|cyberpunk|text|holograms?)\b,?",
        "",
        raw,
        flags=re.IGNORECASE,
    )
    for token in BANNED_PROMPT_TOKENS:
        raw = re.sub(re.escape(token), "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s{2,}", " ", raw).strip(" ,.;:-")

    fallback_scene = _DEFAULT_VIVID_SCENES[variation % len(_DEFAULT_VIVID_SCENES)]
    if len(raw) < 25 or not re.search(r"[a-zA-Z]{4,}", raw):
        return fallback_scene

    low = raw.lower()
    if not any(k in low for k in ("photography", "cinematic", "illustration", "editorial", "magazine", "lighting")):
        raw = (
            f"Vivid cinematic editorial visual: {raw}, rich warm golden daylight, crisp depth of field, "
            "lively atmospheric colors, clean composition with breathing room at the bottom"
        )
    if "no text" not in low and "without any text" not in low and "zero text" not in low:
        raw = f"{raw}, without any text, letters, numbers, or watermarks"
    return raw


def _clip_words(text: str, max_len: int) -> str:
    clean = " ".join((text or "").split()).strip()
    if len(clean) <= max_len:
        return clean
    clipped = clean[:max_len].rstrip(" ,.;:—-")
    if " " in clipped:
        candidate = clipped.rsplit(" ", 1)[0].rstrip(" ,.;:—-")
        if len(candidate) >= max(10, max_len // 3):
            return candidate
    return clipped


def _fit_and_save_image(img_bytes: bytes, output_path: Path, target_size: tuple[int, int]) -> Path:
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


def _extract_cf_image_bytes(resp: Any) -> bytes:
    ctype = (resp.headers.get("Content-Type") or "").lower()
    if "application/json" in ctype:
        data = resp.json()
        b64 = (data.get("result") or {}).get("image")
        if not b64:
            raise RuntimeError(f"Cloudflare image JSON lacked image payload: {str(data)[:200]}")
        return base64.b64decode(b64)
    return resp.content


def _generate_cf_image_model(
    model_id: str,
    transport: str,
    prompt: str,
    output_path: Path,
    session: Any,
    timeout: int = 75,
    target_size: tuple[int, int] = (1280, 720),
) -> Path:
    """Invoke a modern Cloudflare Workers AI image model (FLUX.2 Dev / Leonardo Lucid Origin / Phoenix)."""
    cf_account = get_env("CF_ACCOUNT_ID", "CLOUDFLARE_ACCOUNT_ID")
    cf_token = get_env("CF_API_TOKEN", "CLOUDFLARE_API_TOKEN")
    if not cf_account or not cf_token:
        raise RuntimeError("CF_ACCOUNT_ID / CF_API_TOKEN not configured")

    url = f"https://api.cloudflare.com/client/v4/accounts/{cf_account}/ai/run/{model_id}"
    headers = {"Authorization": f"Bearer {cf_token}"}

    is_square = abs(target_size[0] - target_size[1]) < 40
    req_w, req_h = (1024, 1024) if is_square else ((1120, 640) if transport == "json" else (1024, 576))

    if transport == "multipart":
        files = {
            "prompt": (None, prompt),
            "width": (None, str(req_w)),
            "height": (None, str(req_h)),
            "steps": (None, "12"),
        }
        resp = session.post(url, headers=headers, files=files, timeout=timeout)
    else:
        payload = {
            "prompt": prompt,
            "width": req_w,
            "height": req_h,
            "num_steps": 16,
            "guidance": 4.5,
        }
        resp = session.post(url, headers={**headers, "Content-Type": "application/json"}, json=payload, timeout=timeout)

    resp.raise_for_status()
    img_bytes = _extract_cf_image_bytes(resp)
    if len(img_bytes) < 5000:
        raise RuntimeError(f"Cloudflare {model_id} returned undersized bytes ({len(img_bytes)})")
    return _fit_and_save_image(img_bytes, output_path, target_size)


def _generate_hf_flux(
    prompt: str,
    output_path: Path,
    session: Any,
    timeout: int = 60,
    target_size: tuple[int, int] = (1280, 720),
) -> Path:
    hf_token = get_env("HF_TOKEN", "HUGGINGFACE_TOKEN")
    if not hf_token:
        raise RuntimeError("HF_TOKEN not configured")

    url = "https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-dev"
    headers = {"Authorization": f"Bearer {hf_token}", "Content-Type": "application/json"}
    resp = session.post(url, headers=headers, json={"inputs": prompt}, timeout=timeout)
    resp.raise_for_status()
    if len(resp.content) < 5000:
        raise RuntimeError("HF FLUX returned undersized image")
    return _fit_and_save_image(resp.content, output_path, target_size)


def _generate_gemini_image(
    prompt: str,
    output_path: Path,
    target_size: tuple[int, int] = (1280, 720),
) -> Path:
    api_key = get_env("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not configured")
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=45_000))
    last_exc: Exception | None = None
    aspect = "1:1" if abs(target_size[0] - target_size[1]) < 40 else "16:9"

    for model in get_gemini_image_model_cascade():
        try:
            resp = client.models.generate_images(
                model=model,
                prompt=prompt,
                config=types.GenerateImagesConfig(number_of_images=1, aspect_ratio=aspect),
            )
            images = getattr(resp, "generated_images", None) or []
            if images:
                return _fit_and_save_image(images[0].image.image_bytes, output_path, target_size)
        except Exception as exc:
            last_exc = exc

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
                            return _fit_and_save_image(img_bytes, output_path, target_size)
        except Exception as exc:
            last_exc = exc

    raise RuntimeError(f"Gemini image cascade failed: {last_exc}")


class ArtDirector:
    """
    Generates vivid, lively thumbnail-style visuals:
    1) Creates a rich full-bleed AI scene via FLUX.2 Dev / Leonardo Lucid Origin.
    2) Composites a bold, short preview headline (4–8 words) on top — zero tables, zero walls of text.
    """

    def __init__(
        self,
        http_session: Any | None = None,
        vision_fn: VisionCallable | None = None,
        max_retries: int = 1,
    ) -> None:
        self.session = http_session or requests.Session()
        self.vision_fn = vision_fn
        self.max_retries = max_retries

    def generate_raw_scene(
        self,
        prompt: str,
        output_path: Path | str,
        *,
        use_remote_apis: bool = True,
        target_size: tuple[int, int] = (1280, 720),
        variation: int = 0,
    ) -> tuple[Path | None, str]:
        """Generate a pure text-free lively visual scene via FLUX.2 Dev / Leonardo Lucid Origin."""
        out = Path(output_path)
        if not use_remote_apis:
            return None, "offline"

        # Prefer FLUX.2 Dev (vivid cinematic depth) first, then Leonardo Lucid Origin, then Phoenix
        ordered_cf = sorted(
            CLOUDFLARE_IMAGE_MODELS,
            key=lambda item: 0 if "flux-2-dev" in item[0] else (1 if "lucid-origin" in item[0] else 2),
        )
        clean_prompt = build_clean_flux_prompt(prompt, variation=variation)

        generators: list[tuple[str, Any]] = []
        for model_id, transport in ordered_cf:
            short_name = model_id.split("/")[-1]
            generators.append(
                (
                    f"cf-{short_name}",
                    lambda m=model_id, tr=transport, p=clean_prompt: _generate_cf_image_model(
                        m, tr, p, out, self.session, target_size=target_size
                    ),
                )
            )
        generators.extend(
            [
                ("huggingface-flux", lambda p=clean_prompt: _generate_hf_flux(p, out, self.session, target_size=target_size)),
                ("gemini-imagen", lambda p=clean_prompt: _generate_gemini_image(p, out, target_size=target_size)),
            ]
        )

        for backend_name, fn in generators:
            try:
                fn()
                if out.is_file() and out.stat().st_size > 5000:
                    return out, backend_name
            except Exception as exc:
                logger.info("Scene backend %s failed: %s", backend_name, exc)
        return None, "fallback"

    def generate_16x9_cover(
        self,
        prompt: str,
        output_path: Path | str,
        *,
        title_fallback: str = BRAND_NAME,
        subtitle_fallback: str = "",
        pill_label: str = "",
        overlay_headline: bool = True,
        use_remote_apis: bool = True,
        require_vision_llm: bool = False,
        target_size: tuple[int, int] = (1280, 720),
    ) -> tuple[Path, str]:
        """
        Generate a vivid thumbnail-style visual:
        full-bleed FLUX.2 Dev / Leonardo scene + bold short thesis overlay (when overlay_headline=True).
        """
        out = Path(output_path)
        raw_bg = out.with_name(f"{out.stem}_raw_bg.png")

        try:
            for attempt in range(self.max_retries + 1):
                bg_path, backend = self.generate_raw_scene(
                    prompt,
                    raw_bg,
                    use_remote_apis=use_remote_apis,
                    target_size=target_size,
                    variation=attempt,
                )
                if bg_path and not overlay_headline:
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(bg_path.read_bytes())
                    verdict = verify_visual(
                        out,
                        context=f"Vivid visual scene: {title_fallback}",
                        vision_fn=self.vision_fn,
                        require_llm=require_vision_llm,
                    )
                    if verdict.passed:
                        return out, backend
                    continue

                html_str = build_visual_thumbnail_html(
                    bg_image_path=bg_path,
                    headline=title_fallback or BRAND_NAME,
                    subline=subtitle_fallback,
                    pill=pill_label,
                    width=target_size[0],
                    height=target_size[1],
                    brand_label=BRAND_NAME,
                )
                render_html_to_image(html_str, out, width=target_size[0], height=target_size[1])
                verdict = verify_visual(
                    out,
                    context=f"Thumbnail visual: {title_fallback}",
                    vision_fn=self.vision_fn,
                    require_llm=require_vision_llm,
                )
                if verdict.passed:
                    return out, f"{backend}+thumbnail" if bg_path else "design-system-thumbnail"
        finally:
            if raw_bg.exists():
                try:
                    raw_bg.unlink()
                except Exception:
                    pass

        # Deterministic clean fallback
        safe_spec = VisualSpec(
            kind=VisualKind.DZEN_COVER,
            title=_clip_words(title_fallback or BRAND_NAME, 58) or BRAND_NAME,
            subtitle=_clip_words(subtitle_fallback, 72),
            theme=ThemeMode.DARK,
            width=target_size[0],
            height=target_size[1],
        )
        render_visual_spec(safe_spec, out)
        return out, "design-system-fallback"

    def render_card(
        self,
        spec: VisualSpec,
        output_path: Path | str,
        *,
        require_vision_llm: bool = False,
    ) -> Path:
        """Render a VisualSpec as a clean visual thumbnail (using optional bg_image_path in spec.extra)."""
        out = Path(output_path)
        spec = spec.model_copy(
            update={
                "title": _clip_words(spec.title or BRAND_NAME, 62) or BRAND_NAME,
                "subtitle": _clip_words(spec.subtitle or "", 76),
            }
        )
        render_visual_spec(spec, out)
        verdict = verify_visual(
            out,
            context=f"{spec.kind.value}: {spec.title}",
            vision_fn=self.vision_fn,
            require_llm=require_vision_llm,
        )
        if not verdict.passed:
            raise RuntimeError(f"Card {out} rejected by Vision Gate: {verdict.issues}")
        return out

    def generate_visuals_for_draft(
        self,
        draft: EditorialDraft,
        output_dir: Path | str,
        *,
        use_remote_apis: bool = True,
        require_vision_llm: bool = False,
    ) -> list[Path]:
        """Generate vivid thumbnail-style visuals for all draft slots (every visual has a real lively background!)."""
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        generated: list[Path] = []

        for idx, spec in enumerate(draft.visuals, start=1):
            filename = f"{draft.channel.value}_visual_{idx}.png"
            target = out_dir / filename
            target_size = (spec.width or 1280, spec.height or 720)
            scene_prompt = spec.flux_scene or draft.image_prompt

            # For pure photo slots (e.g. VK slide 1 or Telegram photo), overlay punchy short headline like a thumbnail!
            pill = (spec.extra or {}).get("pill") or (
                f"{spec.slide_index} / {spec.slide_total}"
                if spec.kind == VisualKind.VK_CAROUSEL and spec.slide_total > 1
                else ("РАЗБОР" if idx == 1 else "ГЛАВНОЕ")
            )
            subline = spec.subtitle or (spec.steps[0] if spec.steps else (spec.bullets[0] if spec.bullets else ""))

            path, _backend = self.generate_16x9_cover(
                scene_prompt,
                target,
                title_fallback=_clip_words(spec.title or draft.title, 60),
                subtitle_fallback=_clip_words(subline, 74),
                pill_label=pill,
                overlay_headline=True,
                use_remote_apis=use_remote_apis,
                require_vision_llm=require_vision_llm,
                target_size=target_size,
            )
            generated.append(path)

        return generated
