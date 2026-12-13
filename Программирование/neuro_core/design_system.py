"""Linear / Vercel / Habr Pro HTML/CSS Design System & Playwright Renderer."""

from __future__ import annotations

import html
import os
from pathlib import Path

from neuro_core.config_shared import BRAND_NAME, CHANNEL_HANDLES, DESIGN_PALETTES
from neuro_core.models import ThemeMode, VideoSlide, VisualKind, VisualSpec

_BASE_FONT_CSS = (
    "'Inter', 'Segoe UI', 'Roboto', 'Liberation Sans', 'Noto Sans', system-ui, -apple-system, sans-serif"
)
_MONO_FONT_CSS = (
    "'JetBrains Mono', 'Cascadia Code', 'Fira Code', 'Consolas', 'DejaVu Sans Mono', monospace"
)


def _esc(text: str) -> str:
    return html.escape(text or "", quote=True)


def _palette(theme: ThemeMode | str) -> dict[str, str]:
    key = theme.value if isinstance(theme, ThemeMode) else str(theme).lower()
    return DESIGN_PALETTES.get(key, DESIGN_PALETTES["dark"])


def _base_css(theme: ThemeMode, width: int, height: int) -> str:
    p = _palette(theme)
    grid_color = "rgba(255,255,255,0.035)" if theme == ThemeMode.DARK else "rgba(15,23,42,0.04)"
    return f"""
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
        width: {width}px;
        height: {height}px;
        overflow: hidden;
        background-color: {p['canvas']};
        background-image:
            linear-gradient(to right, {grid_color} 1px, transparent 1px),
            linear-gradient(to bottom, {grid_color} 1px, transparent 1px);
        background-size: 36px 36px;
        color: {p['text']};
        font-family: {_BASE_FONT_CSS};
        -webkit-font-smoothing: antialiased;
    }}
    .frame {{
        width: 100%;
        height: 100%;
        padding: 44px 52px;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        position: relative;
    }}
    .topbar {{
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 16px;
    }}
    .brand-badge {{
        display: inline-flex;
        align-items: center;
        gap: 10px;
        padding: 8px 16px;
        border-radius: 999px;
        background: {p['surface']};
        border: 1px solid {p['border']};
        font-size: 16px;
        font-weight: 600;
        letter-spacing: -0.01em;
        color: {p['text']};
    }}
    .brand-dot {{
        width: 9px;
        height: 9px;
        border-radius: 50%;
        background: {p['accent_alt']};
        flex-shrink: 0;
    }}
    .pill {{
        display: inline-flex;
        align-items: center;
        padding: 7px 14px;
        border-radius: 8px;
        background: {p['surface_alt']};
        border: 1px solid {p['border']};
        font-family: {_MONO_FONT_CSS};
        font-size: 14px;
        font-weight: 600;
        color: {p['accent']};
    }}
    .card {{
        background: {p['surface']};
        border: 1px solid {p['border']};
        border-radius: 16px;
        padding: 28px 32px;
    }}
    .title {{
        font-size: 40px;
        font-weight: 700;
        line-height: 1.16;
        letter-spacing: -0.025em;
        color: {p['text']};
    }}
    .subtitle {{
        margin-top: 12px;
        font-size: 20px;
        line-height: 1.42;
        color: {p['muted']};
    }}
    .code-box {{
        background: {p['code_bg']};
        border: 1px solid {p['border']};
        border-left: 3px solid {p['accent']};
        border-radius: 10px;
        padding: 16px 20px;
        font-family: {_MONO_FONT_CSS};
        font-size: 15px;
        line-height: 1.5;
        color: {p['text']};
        white-space: pre-wrap;
        word-break: break-word;
    }}
    .footer {{
        display: flex;
        align-items: center;
        justify-content: space-between;
        font-size: 15px;
        color: {p['muted']};
        border-top: 1px solid {p['border']};
        padding-top: 16px;
    }}
    """


def build_tg_card_html(spec: VisualSpec) -> str:
    """Build Linear/Vercel Pro HTML for Telegram card (1200x675)."""
    p = _palette(spec.theme)
    w, h = spec.width or 1200, spec.height or 675
    badge = spec.badge or f"{BRAND_NAME} • {CHANNEL_HANDLES['telegram']}"
    items = spec.steps or spec.bullets
    items_html = "".join(
        f"""
        <div class="step-item">
            <span class="step-num">{idx:02d}</span>
            <span class="step-txt">{_esc(item)}</span>
        </div>
        """
        for idx, item in enumerate(items[:4], start=1)
    )
    code_html = f'<div class="code-box" style="margin-top:16px;">{_esc(spec.code_snippet[:240])}</div>' if spec.code_snippet else ""

    return f"""<!DOCTYPE html>
<html lang="ru">
<head><meta charset="utf-8"><style>
{_base_css(spec.theme, w, h)}
.title {{ font-size: 36px; max-width: 1040px; }}
.grid {{ display: grid; grid-template-columns: 1fr; gap: 12px; margin-top: 22px; }}
.step-item {{
    display: flex; align-items: center; gap: 14px;
    background: {p['surface']}; border: 1px solid {p['border']};
    border-radius: 12px; padding: 13px 18px;
}}
.step-num {{
    font-family: {_MONO_FONT_CSS}; font-size: 14px; font-weight: 700;
    color: {p['accent']}; background: {p['surface_alt']};
    border: 1px solid {p['border']}; border-radius: 7px; padding: 4px 9px;
}}
.step-txt {{ font-size: 18px; line-height: 1.35; color: {p['text']}; font-weight: 500; }}
</style></head>
<body>
<div class="frame">
    <div class="topbar">
        <div class="brand-badge"><span class="brand-dot"></span><span>{_esc(badge)}</span></div>
        <div class="pill">PRACTICAL BRIEF • 2026</div>
    </div>
    <div>
        <div class="title">{_esc(spec.title)}</div>
        {f'<div class="subtitle">{_esc(spec.subtitle)}</div>' if spec.subtitle else ''}
        {f'<div class="grid">{items_html}</div>' if items_html else ''}
        {code_html}
    </div>
    <div class="footer">
        <span>{BRAND_NAME} — ИИ и автоматизация без воды</span>
        <span>{_esc(spec.footer_cta or CHANNEL_HANDLES['telegram'])}</span>
    </div>
</div>
</body></html>"""


def build_vk_carousel_html(spec: VisualSpec) -> str:
    """Build Linear/Vercel Pro HTML for VK carousel slide (1080x1080)."""
    p = _palette(spec.theme)
    w, h = spec.width or 1080, spec.height or 1080
    badge = spec.badge or f"{BRAND_NAME} • {CHANNEL_HANDLES['vk']}"
    points = spec.steps or spec.bullets
    points_html = "".join(
        f"""
        <div class="vk-point">
            <div class="vk-num">{idx:02d}</div>
            <div class="vk-text">{_esc(pt)}</div>
        </div>
        """
        for idx, pt in enumerate(points[:4], start=1)
    )
    code_html = f'<div class="code-box" style="margin-top:22px;font-size:18px;">{_esc(spec.code_snippet[:380])}</div>' if spec.code_snippet else ""

    return f"""<!DOCTYPE html>
<html lang="ru">
<head><meta charset="utf-8"><style>
{_base_css(spec.theme, w, h)}
.frame {{ padding: 56px; }}
.title {{ font-size: 46px; line-height: 1.15; }}
.subtitle {{ font-size: 24px; margin-top: 16px; }}
.vk-list {{ display: flex; flex-direction: column; gap: 18px; margin-top: 34px; }}
.vk-point {{
    display: flex; align-items: flex-start; gap: 18px;
    background: {p['surface']}; border: 1px solid {p['border']};
    border-radius: 16px; padding: 22px 24px;
}}
.vk-num {{
    font-family: {_MONO_FONT_CSS}; font-size: 18px; font-weight: 700;
    color: {p['accent_alt']}; background: {p['surface_alt']};
    border: 1px solid {p['border']}; border-radius: 10px;
    padding: 6px 12px; flex-shrink: 0;
}}
.vk-text {{ font-size: 23px; line-height: 1.38; color: {p['text']}; font-weight: 500; }}
</style></head>
<body>
<div class="frame">
    <div class="topbar">
        <div class="brand-badge"><span class="brand-dot"></span><span>{_esc(badge)}</span></div>
        <div class="pill">СЛАЙД {spec.slide_index}/{max(spec.slide_total, 1)}</div>
    </div>
    <div>
        <div class="title">{_esc(spec.title)}</div>
        {f'<div class="subtitle">{_esc(spec.subtitle)}</div>' if spec.subtitle else ''}
        {f'<div class="vk-list">{points_html}</div>' if points_html else ''}
        {code_html}
    </div>
    <div class="footer" style="font-size:18px;">
        <span>{_esc(spec.footer_cta or 'Подборка промптов и схем: @neuro_tech2026')}</span>
        <span>{CHANNEL_HANDLES['vk']}</span>
    </div>
</div>
</body></html>"""


def build_dzen_diagram_html(spec: VisualSpec) -> str:
    """Build horizontal workflow/architecture diagram or comparison table for Dzen (1280x720)."""
    p = _palette(spec.theme)
    w, h = spec.width or 1280, spec.height or 720
    badge = spec.badge or f"{BRAND_NAME} • {CHANNEL_HANDLES['dzen']}"

    if spec.kind == VisualKind.DZEN_COMPARISON and spec.comparison_rows:
        rows_html = ""
        for r_idx, row in enumerate(spec.comparison_rows[:6]):
            tag = "th" if r_idx == 0 else "td"
            cells = "".join(f"<{tag}>{_esc(str(cell))}</{tag}>" for cell in row[:4])
            rows_html += f"<tr>{cells}</tr>"
        body_block = f"""
        <table class="cmp-table">
            <tbody>{rows_html}</tbody>
        </table>
        """
    else:
        steps = spec.steps or spec.bullets or [
            "Сбор контекста и источников",
            "Обработка моделью по шаблону",
            "Проверка качества и публикация",
        ]
        nodes: list[str] = []
        for idx, st in enumerate(steps[:4], start=1):
            nodes.append(
                f"""
                <div class="flow-node">
                    <div class="flow-head">ЭТАП {idx:02d}</div>
                    <div class="flow-text">{_esc(st)}</div>
                </div>
                """
            )
            if idx < len(steps[:4]):
                nodes.append('<div class="flow-arrow">→</div>')
        body_block = f'<div class="flow-row">{"".join(nodes)}</div>'
        if spec.code_snippet:
            body_block += f'<div class="code-box" style="margin-top:22px;">{_esc(spec.code_snippet[:260])}</div>'

    return f"""<!DOCTYPE html>
<html lang="ru">
<head><meta charset="utf-8"><style>
{_base_css(spec.theme, w, h)}
.title {{ font-size: 36px; }}
.flow-row {{
    display: flex; align-items: stretch; justify-content: space-between;
    gap: 12px; margin-top: 28px;
}}
.flow-node {{
    flex: 1; background: {p['surface']}; border: 1px solid {p['border']};
    border-top: 3px solid {p['accent']}; border-radius: 14px; padding: 22px 20px;
    display: flex; flex-direction: column; gap: 12px;
}}
.flow-head {{
    font-family: {_MONO_FONT_CSS}; font-size: 13px; font-weight: 700; color: {p['accent']};
}}
.flow-text {{ font-size: 18px; line-height: 1.4; color: {p['text']}; font-weight: 500; }}
.flow-arrow {{
    display: flex; align-items: center; font-size: 26px; font-weight: 700; color: {p['accent_alt']};
}}
.cmp-table {{
    width: 100%; border-collapse: collapse; margin-top: 24px;
    background: {p['surface']}; border: 1px solid {p['border']}; border-radius: 12px; overflow: hidden;
}}
.cmp-table th, .cmp-table td {{
    padding: 15px 18px; text-align: left; border-bottom: 1px solid {p['border']}; font-size: 17px;
}}
.cmp-table th {{
    background: {p['surface_alt']}; color: {p['accent']};
    font-family: {_MONO_FONT_CSS}; font-size: 14px; text-transform: uppercase;
}}
</style></head>
<body>
<div class="frame">
    <div class="topbar">
        <div class="brand-badge"><span class="brand-dot"></span><span>{_esc(badge)}</span></div>
        <div class="pill">ARCHITECTURE / SCHEMA</div>
    </div>
    <div>
        <div class="title">{_esc(spec.title)}</div>
        {f'<div class="subtitle">{_esc(spec.subtitle)}</div>' if spec.subtitle else ''}
        {body_block}
    </div>
    <div class="footer">
        <span>{BRAND_NAME} — Практический разбор</span>
        <span>Промпты и шаблоны: @neuro_tech2026</span>
    </div>
</div>
</body></html>"""


def build_dzen_cover_html(spec: VisualSpec) -> str:
    """Clean editorial cover template for Dzen fallback (1280x720)."""
    p = _palette(spec.theme)
    w, h = spec.width or 1280, spec.height or 720
    badge = spec.badge or f"{BRAND_NAME} • {CHANNEL_HANDLES['dzen']}"
    tags = spec.bullets[:3] or ["Автоматизация", "Промпт-инжиниринг", "Практика 2026"]
    chips = "".join(f'<span class="pill">{_esc(t)}</span>' for t in tags)

    return f"""<!DOCTYPE html>
<html lang="ru">
<head><meta charset="utf-8"><style>
{_base_css(spec.theme, w, h)}
.cover-card {{
    background: {p['surface']}; border: 1px solid {p['border']};
    border-left: 5px solid {p['accent']}; border-radius: 20px;
    padding: 44px 48px;
}}
.title {{ font-size: 46px; line-height: 1.15; }}
.subtitle {{ font-size: 23px; margin-top: 18px; max-width: 960px; }}
.chips {{ display: flex; gap: 12px; margin-top: 28px; flex-wrap: wrap; }}
</style></head>
<body>
<div class="frame">
    <div class="topbar">
        <div class="brand-badge"><span class="brand-dot"></span><span>{_esc(badge)}</span></div>
        <div class="pill">EDITORIAL BRIEF</div>
    </div>
    <div class="cover-card">
        <div class="title">{_esc(spec.title)}</div>
        {f'<div class="subtitle">{_esc(spec.subtitle)}</div>' if spec.subtitle else ''}
        <div class="chips">{chips}</div>
    </div>
    <div class="footer">
        <span>{BRAND_NAME} — Разборы без воды</span>
        <span>{CHANNEL_HANDLES['dzen']}</span>
    </div>
</div>
</body></html>"""


def build_video_frame_html(
    slide: VideoSlide,
    *,
    total_slides: int,
    channel: str = "vk",
    theme: ThemeMode = ThemeMode.DARK,
) -> str:
    """Build vertical 9:16 HTML frame (1080x1920) for FFmpeg video assembly."""
    p = _palette(theme)
    w, h = 1080, 1920
    handle = CHANNEL_HANDLES.get(channel, CHANNEL_HANDLES["vk"])
    points_html = "".join(
        f"""
        <div class="v-item">
            <span class="v-idx">{idx:02d}</span>
            <span class="v-txt">{_esc(pt)}</span>
        </div>
        """
        for idx, pt in enumerate(slide.body_points[:4], start=1)
    )
    code_html = f'<div class="code-box" style="margin-top:28px;font-size:24px;padding:24px 28px;">{_esc(slide.code_snippet[:320])}</div>' if slide.code_snippet else ""

    return f"""<!DOCTYPE html>
<html lang="ru">
<head><meta charset="utf-8"><style>
{_base_css(theme, w, h)}
.frame {{ padding: 84px 64px; }}
.brand-badge {{ font-size: 24px; padding: 14px 24px; }}
.brand-dot {{ width: 14px; height: 14px; }}
.pill {{ font-size: 20px; padding: 10px 18px; }}
.kicker {{
    font-family: {_MONO_FONT_CSS}; font-size: 22px; font-weight: 700;
    color: {p['accent_alt']}; letter-spacing: 0.04em; text-transform: uppercase;
    margin-bottom: 18px;
}}
.title {{ font-size: 62px; line-height: 1.12; }}
.v-list {{ display: flex; flex-direction: column; gap: 22px; margin-top: 42px; }}
.v-item {{
    display: flex; align-items: flex-start; gap: 22px;
    background: {p['surface']}; border: 1px solid {p['border']};
    border-radius: 20px; padding: 28px 30px;
}}
.v-idx {{
    font-family: {_MONO_FONT_CSS}; font-size: 22px; font-weight: 700;
    color: {p['accent']}; background: {p['surface_alt']};
    border: 1px solid {p['border']}; border-radius: 10px; padding: 8px 14px;
}}
.v-txt {{ font-size: 32px; line-height: 1.35; color: {p['text']}; font-weight: 500; }}
.footer {{ font-size: 22px; padding-top: 24px; }}
</style></head>
<body>
<div class="frame">
    <div class="topbar">
        <div class="brand-badge"><span class="brand-dot"></span><span>{BRAND_NAME}</span></div>
        <div class="pill">{slide.index}/{max(total_slides, 1)}</div>
    </div>
    <div>
        {f'<div class="kicker">{_esc(slide.kicker)}</div>' if slide.kicker else ''}
        <div class="title">{_esc(slide.headline)}</div>
        {f'<div class="v-list">{points_html}</div>' if points_html else ''}
        {code_html}
    </div>
    <div class="footer">
        <span>{_esc(handle)}</span>
        <span>@neuro_tech2026</span>
    </div>
</div>
</body></html>"""


def _find_cached_chromium_exe() -> str | None:
    """Locate an already-installed Playwright Chromium/headless-shell binary as fallback."""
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


def render_html_to_image(
    html_content: str,
    output_path: Path | str,
    *,
    width: int,
    height: int,
    image_format: str = "png",
) -> Path:
    """Render standalone HTML string via headless Playwright Chromium to PNG/JPEG."""
    from playwright.sync_api import sync_playwright

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img_type = "jpeg" if image_format.lower() in ("jpg", "jpeg") else "png"

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception:
            fallback_exe = _find_cached_chromium_exe()
            if not fallback_exe:
                raise
            browser = p.chromium.launch(headless=True, executable_path=fallback_exe)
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


def render_visual_spec(spec: VisualSpec, output_path: Path | str) -> Path:
    """Render any non-FLUX VisualSpec to a crisp image file using Playwright."""
    if spec.kind == VisualKind.TG_CARD:
        w, h = spec.width or 1200, spec.height or 675
        spec_copy = spec.model_copy(update={"width": w, "height": h})
        return render_html_to_image(build_tg_card_html(spec_copy), output_path, width=w, height=h)

    if spec.kind == VisualKind.VK_CAROUSEL:
        w, h = spec.width or 1080, spec.height or 1080
        spec_copy = spec.model_copy(update={"width": w, "height": h})
        return render_html_to_image(build_vk_carousel_html(spec_copy), output_path, width=w, height=h)

    if spec.kind in (VisualKind.DZEN_DIAGRAM, VisualKind.DZEN_COMPARISON):
        w, h = spec.width or 1280, spec.height or 720
        spec_copy = spec.model_copy(update={"width": w, "height": h})
        return render_html_to_image(build_dzen_diagram_html(spec_copy), output_path, width=w, height=h)

    w, h = spec.width or 1280, spec.height or 720
    spec_copy = spec.model_copy(update={"width": w, "height": h})
    return render_html_to_image(build_dzen_cover_html(spec_copy), output_path, width=w, height=h)
