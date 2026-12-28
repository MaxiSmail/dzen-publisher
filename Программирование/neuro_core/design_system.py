"""Expressive Magazine Thumbnail Design System (Mixed Serif Italic + Bold Sans Typography, Vivid Visuals, Zero Tables)."""

from __future__ import annotations

import base64
import html
import os
import re
from pathlib import Path

from neuro_core.config_shared import BRAND_NAME, DESIGN_PALETTES
from neuro_core.models import ThemeMode, VideoSlide, VisualKind, VisualSpec

_SANS_FONT_CSS = "'Inter', 'Segoe UI', 'Roboto', 'Arial', system-ui, -apple-system, sans-serif"
_SERIF_FONT_CSS = "'Georgia', 'Palatino Linotype', 'Cambria', 'Times New Roman', serif"


def _esc(text: str) -> str:
    return html.escape(text or "", quote=True)


def _palette(theme: ThemeMode | str) -> dict[str, str]:
    key = theme.value if isinstance(theme, ThemeMode) else str(theme).lower()
    return DESIGN_PALETTES.get(key, DESIGN_PALETTES["dark"])


def _image_to_data_uri(image_path: Path | str | None) -> str:
    if not image_path:
        return ""
    p = Path(image_path)
    if not p.is_file():
        return ""
    raw = p.read_bytes()
    ext = p.suffix.lower()
    mime = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png"
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def _clip_short_thesis(text: str, max_words: int = 8, max_chars: int = 58) -> str:
    """Keep thumbnail overlay headlines punchy and scannable."""
    clean = " ".join((text or "").split()).strip(" .,:;—-")
    if not clean:
        return ""
    words = clean.split()
    if len(words) > max_words:
        clean = " ".join(words[:max_words]).rstrip(" ,.;:—-")
    if len(clean) > max_chars:
        cut = clean[:max_chars].rsplit(" ", 1)[0].rstrip(" ,.;:—-")
        clean = cut or clean[:max_chars]
    return clean


def _stylize_headline_html(headline: str) -> str:
    """
    Create expressive editorial contrast inside the headline:
    mixes bold geometric sans with a warm serif italic highlight on the punchiest phrase
    (e.g. 'за 3 минуты', '5 промптов', 'ИИ льёт воду', or the final 2–3 impactful words).
    """
    clean = _clip_short_thesis(headline, max_words=9, max_chars=64) or BRAND_NAME

    # 1. Highlight time/metric/count phrases like "за 3 минуты", "за 20 секунд", "час каждый день"
    m_tail = re.search(r"(\bза\s+\d+\s+[а-яА-ЯёЁa-zA-Z]+|\bчас\s+каждый\s+день|\bв\s+\d+\s+раза?)$", clean, flags=re.IGNORECASE)
    if m_tail:
        before = clean[: m_tail.start()].rstrip()
        accent = m_tail.group(1)
        return f'{_esc(before)} <span class="hl-italic">{_esc(accent)}</span>'

    # 2. Highlight leading count phrase like "5 промптов" or "3 ошибки" when followed by comma/clause
    m_lead = re.match(r"^(\d+\s+[а-яА-ЯёЁa-zA-Z]+)(,\s*|\s+)(.+)$", clean)
    if m_lead:
        lead = m_lead.group(1)
        sep = m_lead.group(2)
        rest = m_lead.group(3)
        # Keep lead bold+accented and turn the final 2 words into expressive serif italic
        rest_words = rest.split()
        if len(rest_words) >= 3:
            mid = " ".join(rest_words[:-2])
            tail = " ".join(rest_words[-2:])
            return (
                f'<span class="hl-num">{_esc(lead)}</span>{_esc(sep)}'
                f'{_esc(mid)} <span class="hl-italic">{_esc(tail)}</span>'
            )
        return f'<span class="hl-num">{_esc(lead)}</span>{_esc(sep)}<span class="hl-italic">{_esc(rest)}</span>'

    # 3. Default editorial split: bold sans first half + expressive warm serif italic punchline (last 2 words)
    words = clean.split()
    if len(words) >= 4:
        split_at = len(words) - 2
        first = " ".join(words[:split_at])
        second = " ".join(words[split_at:])
        return f'{_esc(first)} <span class="hl-italic">{_esc(second)}</span>'
    return _esc(clean)


def build_visual_thumbnail_html(
    *,
    bg_image_path: Path | str | None,
    headline: str,
    subline: str = "",
    pill: str = "",
    width: int = 1280,
    height: int = 720,
    brand_label: str = BRAND_NAME,
    layout: str = "bottom",  # "bottom" | "left"
) -> str:
    """
    Composite a vivid full-bleed AI visual with expressive magazine typography:
    mixed bold sans + warm serif italic accent + refined italic subline with accent rule.
    """
    bg_uri = _image_to_data_uri(bg_image_path)
    styled_head = _stylize_headline_html(headline or brand_label)
    short_sub = _clip_short_thesis(subline, max_words=10, max_chars=74) if subline else ""
    short_pill = _clip_short_thesis(pill, max_words=3, max_chars=24) if pill else ""

    is_square = abs(width - height) < 40
    head_size = 58 if is_square else (64 if len(headline or "") <= 34 else 54)
    sub_size = 25 if is_square else 24
    pad = "56px" if is_square else "50px 64px"

    if bg_uri:
        bg_css = f"background-image: url('{bg_uri}'); background-size: cover; background-position: center;"
        if layout == "left":
            scrim_css = (
                "background: linear-gradient(95deg, rgba(14,15,20,0.90) 0%, rgba(14,15,20,0.70) 50%, rgba(14,15,20,0.12) 100%);"
            )
            align_css = "justify-content: center; max-width: 72%;"
        else:
            scrim_css = (
                "background: linear-gradient(180deg, rgba(14,15,20,0.20) 0%, rgba(14,15,20,0.08) 36%, rgba(14,15,20,0.78) 74%, rgba(14,15,20,0.95) 100%);"
            )
            align_css = "justify-content: flex-end; max-width: 94%;"
    else:
        bg_css = "background: radial-gradient(circle at 82% 20%, #D9693E 0%, #243447 45%, #12151B 100%);"
        scrim_css = "background: linear-gradient(180deg, rgba(14,15,20,0.08) 0%, rgba(14,15,20,0.58) 100%);"
        align_css = "justify-content: flex-end; max-width: 92%;"

    return f"""<!DOCTYPE html>
<html lang="ru">
<head><meta charset="utf-8"><style>
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{
    width: {width}px;
    height: {height}px;
    overflow: hidden;
    font-family: {_SANS_FONT_CSS};
    -webkit-font-smoothing: antialiased;
}}
.canvas {{
    width: 100%;
    height: 100%;
    position: relative;
    {bg_css}
}}
.scrim {{
    position: absolute;
    inset: 0;
    {scrim_css}
}}
.content {{
    position: relative;
    z-index: 2;
    width: 100%;
    height: 100%;
    padding: {pad};
    display: flex;
    flex-direction: column;
    justify-content: space-between;
}}
.top-row {{
    display: flex;
    align-items: center;
    justify-content: space-between;
}}
.brand-pill {{
    display: inline-flex;
    align-items: center;
    gap: 10px;
    padding: 9px 18px;
    border-radius: 999px;
    background: rgba(15, 17, 22, 0.56);
    backdrop-filter: blur(10px);
    border: 1px solid rgba(255, 255, 255, 0.18);
    color: #F8F6F0;
    font-family: {_SERIF_FONT_CSS};
    font-style: italic;
    font-size: 18px;
    font-weight: 400;
    letter-spacing: 0.01em;
}}
.brand-dot {{
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #F49368;
}}
.tag-pill {{
    display: inline-flex;
    align-items: center;
    padding: 8px 18px;
    border-radius: 6px;
    background: rgba(228, 103, 59, 0.94);
    color: #FFFFFF;
    font-size: 13.5px;
    font-weight: 800;
    letter-spacing: 0.11em;
    text-transform: uppercase;
    box-shadow: 0 6px 20px rgba(228, 103, 59, 0.36);
}}
.text-zone {{
    display: flex;
    flex-direction: column;
    gap: 18px;
    {align_css}
}}
.headline {{
    font-size: {head_size}px;
    font-weight: 800;
    line-height: 1.10;
    letter-spacing: -0.025em;
    color: #FFFFFF;
    text-shadow: 0 4px 26px rgba(0, 0, 0, 0.58);
}}
.hl-num {{
    color: #F7C59F;
}}
.hl-italic {{
    font-family: {_SERIF_FONT_CSS};
    font-style: italic;
    font-weight: 400;
    color: #F6AD7B;
    letter-spacing: -0.01em;
    border-bottom: 3px solid rgba(246, 173, 123, 0.55);
    padding-bottom: 2px;
}}
.subline-wrap {{
    display: flex;
    align-items: center;
    gap: 14px;
}}
.subline-bar {{
    width: 34px;
    height: 2px;
    background: #F49368;
    border-radius: 2px;
    flex-shrink: 0;
}}
.subline {{
    font-family: {_SERIF_FONT_CSS};
    font-style: italic;
    font-size: {sub_size}px;
    font-weight: 400;
    line-height: 1.32;
    color: rgba(250, 246, 240, 0.92);
    text-shadow: 0 2px 14px rgba(0, 0, 0, 0.52);
}}
</style></head>
<body>
<div class="canvas">
    <div class="scrim"></div>
    <div class="content">
        <div class="top-row">
            <div class="brand-pill"><span class="brand-dot"></span><span>{_esc(brand_label)}</span></div>
            {f'<div class="tag-pill">{_esc(short_pill)}</div>' if short_pill else ''}
        </div>
        <div class="text-zone">
            <div class="headline">{styled_head}</div>
            {f'<div class="subline-wrap"><span class="subline-bar"></span><div class="subline">{_esc(short_sub)}</div></div>' if short_sub else ''}
        </div>
    </div>
</div>
</body></html>"""


def build_tg_card_html(spec: VisualSpec) -> str:
    """Expressive thumbnail card for Telegram (1200x675)."""
    bg_path = (spec.extra or {}).get("bg_image_path")
    sub = spec.subtitle or (spec.steps[0] if spec.steps else (spec.bullets[0] if spec.bullets else ""))
    return build_visual_thumbnail_html(
        bg_image_path=bg_path,
        headline=spec.title,
        subline=sub,
        pill=(spec.extra or {}).get("pill") or "РАЗБОР",
        width=spec.width or 1200,
        height=spec.height or 675,
        brand_label=BRAND_NAME,
    )


def build_vk_carousel_html(spec: VisualSpec) -> str:
    """Expressive thumbnail slide for VK (1080x1080)."""
    bg_path = (spec.extra or {}).get("bg_image_path")
    sub = spec.subtitle
    if not sub:
        items = spec.steps or spec.bullets
        sub = items[0] if items else ""
    slide_pill = f"{spec.slide_index} / {max(spec.slide_total, 1)}" if spec.slide_total > 1 else "ПРАКТИКА"
    return build_visual_thumbnail_html(
        bg_image_path=bg_path,
        headline=spec.title,
        subline=sub,
        pill=slide_pill,
        width=spec.width or 1080,
        height=spec.height or 1080,
        brand_label=BRAND_NAME,
    )


def build_dzen_diagram_html(spec: VisualSpec) -> str:
    """Expressive thumbnail highlight card for Dzen (1280x720) — zero tables."""
    bg_path = (spec.extra or {}).get("bg_image_path")
    sub = spec.subtitle
    if not sub:
        items = spec.steps or spec.bullets
        sub = " · ".join(_clip_short_thesis(x, max_words=4, max_chars=26) for x in items[:2]) if items else ""
    pill = (spec.extra or {}).get("pill") or "ГЛАВНОЕ"
    return build_visual_thumbnail_html(
        bg_image_path=bg_path,
        headline=spec.title,
        subline=sub,
        pill=pill,
        width=spec.width or 1280,
        height=spec.height or 720,
        brand_label=BRAND_NAME,
    )


def build_dzen_cover_html(spec: VisualSpec) -> str:
    """Expressive thumbnail cover for Dzen (1280x720)."""
    bg_path = (spec.extra or {}).get("bg_image_path")
    return build_visual_thumbnail_html(
        bg_image_path=bg_path,
        headline=spec.title,
        subline=spec.subtitle,
        pill=(spec.extra or {}).get("pill") or "ЛИЧНЫЙ ОПЫТ",
        width=spec.width or 1280,
        height=spec.height or 720,
        brand_label=BRAND_NAME,
    )


def build_video_frame_html(
    slide: VideoSlide,
    *,
    total_slides: int,
    channel: str = "vk",
    theme: ThemeMode = ThemeMode.DARK,
) -> str:
    sub = slide.body_points[0] if slide.body_points else ""
    return build_visual_thumbnail_html(
        bg_image_path=None,
        headline=slide.headline,
        subline=sub,
        pill=f"{slide.index}/{max(total_slides, 1)}",
        width=1080,
        height=1920,
        brand_label=BRAND_NAME,
    )


def _find_cached_chromium_exe() -> str | None:
    roots: list[Path] = []
    local_app_data = os.getenv("LOCALAPPDATA")
    if local_app_data:
        roots.append(Path(local_app_data) / "ms-playwright")
    roots.append(Path.home() / "AppData" / "Local" / "ms-playwright")
    roots.append(Path.home() / ".cache" / "ms-playwright")

    patterns = (
        "chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell*",
        "chromium-*/chrome-*/chrome*",
        "chromium-*/chrome-linux/chrome",
    )
    for root in roots:
        if not root.is_dir():
            continue
        for pat in patterns:
            for cand in sorted(root.glob(pat), reverse=True):
                if cand.is_file() and cand.suffix in ("", ".exe"):
                    return str(cand)
    return None


def _launch_chromium(playwright_obj):
    try:
        return playwright_obj.chromium.launch(headless=True)
    except Exception:
        fallback_exe = _find_cached_chromium_exe()
        if not fallback_exe:
            raise
        return playwright_obj.chromium.launch(headless=True, executable_path=fallback_exe)


def render_html_to_image(
    html_content: str,
    output_path: Path | str,
    *,
    width: int,
    height: int,
    image_format: str = "png",
) -> Path:
    from playwright.sync_api import sync_playwright

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img_type = "jpeg" if image_format.lower() in ("jpg", "jpeg") else "png"

    with sync_playwright() as p:
        browser = _launch_chromium(p)
        try:
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
            page.set_content(html_content, wait_until="load")
            screenshot_kwargs: dict = {"path": str(out), "type": img_type}
            if img_type == "jpeg":
                screenshot_kwargs["quality"] = 92
            page.screenshot(**screenshot_kwargs)
        finally:
            browser.close()
    return out


def render_html_to_pdf(
    html_content: str,
    output_pdf: Path | str,
    *,
    page_format: str = "A4",
) -> Path:
    from playwright.sync_api import sync_playwright

    out = Path(output_pdf)
    out.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = _launch_chromium(p)
        try:
            page = browser.new_page(viewport={"width": 794, "height": 1123})
            page.set_content(html_content, wait_until="load")
            page.pdf(
                path=str(out),
                format=page_format,
                print_background=True,
                margin={"top": "0mm", "right": "0mm", "bottom": "0mm", "left": "0mm"},
            )
        finally:
            browser.close()
    return out


def render_visual_spec(spec: VisualSpec, output_path: Path | str) -> Path:
    if spec.kind == VisualKind.TG_CARD:
        w, h = spec.width or 1200, spec.height or 675
        return render_html_to_image(build_tg_card_html(spec.model_copy(update={"width": w, "height": h})), output_path, width=w, height=h)

    if spec.kind == VisualKind.VK_CAROUSEL:
        w, h = spec.width or 1080, spec.height or 1080
        return render_html_to_image(build_vk_carousel_html(spec.model_copy(update={"width": w, "height": h})), output_path, width=w, height=h)

    if spec.kind in (VisualKind.DZEN_DIAGRAM, VisualKind.DZEN_COMPARISON):
        w, h = spec.width or 1280, spec.height or 720
        return render_html_to_image(build_dzen_diagram_html(spec.model_copy(update={"width": w, "height": h})), output_path, width=w, height=h)

    w, h = spec.width or 1280, spec.height or 720
    return render_html_to_image(build_dzen_cover_html(spec.model_copy(update={"width": w, "height": h})), output_path, width=w, height=h)
