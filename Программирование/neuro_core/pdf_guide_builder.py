"""Expressive Editorial PDF Prompt Guide Builder for Telegram («НейроСети 2027» — zero 'шпаргалка' wording)."""

from __future__ import annotations

import base64
import html
import re
from pathlib import Path
from typing import Any

from neuro_core.config_shared import (
    BRAND_NAME,
    DZEN_URL,
    TELEGRAM_CHANNEL,
    TELEGRAM_URL,
    VK_URL,
)
from neuro_core.design_system import _stylize_headline_html, render_html_to_pdf


def _esc(text: str) -> str:
    return html.escape(text or "", quote=True)


def _img_data_uri(path: Path | str | None) -> str:
    if not path:
        return ""
    p = Path(path)
    if not p.is_file():
        return ""
    mime = "image/jpeg" if p.suffix.lower() in (".jpg", ".jpeg") else "image/png"
    return f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode('ascii')}"


def _format_prompt_with_highlights(prompt_text: str) -> str:
    """Escape prompt text and softly highlight [PLACEHOLDERS] so the reader sees instantly what to replace."""
    escaped = _esc(prompt_text or "")
    return re.sub(
        r"(\[[^\[\]]{2,80}\])",
        r'<span class="ph">\1</span>',
        escaped,
    )


def parse_markdown_pack_to_sections(md_path: Path) -> tuple[str, str, list[dict[str, str]]]:
    """Parse a prompt pack .md into clean short sections (title, 1-line intro, compact prompt cards)."""
    raw = md_path.read_text(encoding="utf-8")
    title = md_path.stem.replace("-", " ").title()
    intro_lines: list[str] = []
    sections: list[dict[str, str]] = []

    current: dict[str, str] | None = None
    in_code = False
    code_buf: list[str] = []

    for raw_line in raw.splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()

        if stripped.startswith("```"):
            if in_code:
                if current is not None:
                    current["prompt"] = "\n".join(code_buf).strip()
                code_buf = []
                in_code = False
            else:
                in_code = True
                code_buf = []
            continue

        if in_code:
            code_buf.append(line)
            continue

        if stripped.startswith("# ") and not sections:
            title = stripped[2:].strip()
            continue

        if stripped.startswith("## "):
            if current is not None:
                sections.append(current)
            current = {"heading": stripped[3:].strip(), "when": "", "prompt": ""}
            continue

        if stripped.startswith(">") or stripped == "---" or not stripped:
            continue

        clean_note = re.sub(r"\*\*(.*?)\*\*", r"\1", stripped)
        clean_note = re.sub(r"^Когда применять:\s*", "", clean_note, flags=re.IGNORECASE)
        if current is None:
            intro_lines.append(clean_note)
        else:
            if not current["when"]:
                current["when"] = clean_note

    if current is not None:
        sections.append(current)

    intro = " ".join(intro_lines).strip()
    if len(intro) > 155:
        intro = intro[:152].rsplit(" ", 1)[0].rstrip(" ,.;:-") + "."
    return title, intro, sections


def build_pdf_guide_html(
    title: str,
    intro: str,
    sections: list[dict[str, str]],
    *,
    subtitle: str = "Рабочие шаблоны для копирования за секунду",
    banner_image_path: Path | str | None = None,
    dzen_url: str = DZEN_URL,
) -> str:
    """
    Build an expressive, airy, mobile-first editorial PDF guide:
    - Vivid hero visual banner with mixed bold sans + warm serif italic title
    - Large italic serif editorial numbers (01, 02, 03)
    - Serif titles paired with graceful italic notes and highlighted [placeholders]
    """
    banner_uri = _img_data_uri(banner_image_path)
    if banner_uri:
        hero_bg = (
            "background-image: linear-gradient(180deg, rgba(16,18,24,0.32) 0%, rgba(16,18,24,0.90) 100%), "
            f"url('{banner_uri}'); background-size: cover; background-position: center;"
        )
    else:
        hero_bg = "background: linear-gradient(135deg, #1E293B 0%, #334155 55%, #C85A32 100%);"

    styled_title = _stylize_headline_html(title)

    cards_html = []
    for idx, sec in enumerate(sections[:5], start=1):
        heading = re.sub(r"^\d+\.\s*", "", sec.get("heading", f"Промпт {idx}")).strip()
        when = (sec.get("when") or "").strip()
        if len(when) > 120:
            when = when[:117].rsplit(" ", 1)[0].rstrip(" ,.;:-") + "."
        prompt_text = (sec.get("prompt") or "").strip()
        prompt_html = _format_prompt_with_highlights(prompt_text)
        cards_html.append(
            f"""
            <section class="item">
                <div class="item-head">
                    <span class="num">{idx:02d}</span>
                    <div>
                        <h2>{_esc(heading)}</h2>
                        {f'<p class="tip">{_esc(when)}</p>' if when else ''}
                    </div>
                </div>
                {f'<div class="prompt-wrap"><div class="prompt">{prompt_html}</div></div>' if prompt_text else ''}
            </section>
            """
        )

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<style>
@page {{
    size: A4;
    margin: 12mm;
}}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{
    background: #FAF7F2;
    color: #1A1918;
    font-family: 'Inter', 'Segoe UI', 'Roboto', 'Arial', sans-serif;
    padding: 20px 26px;
}}
.hero {{
    {hero_bg}
    border-radius: 20px;
    padding: 36px 34px 32px 34px;
    color: #FFFFFF;
    margin-bottom: 24px;
}}
.hero-tag {{
    display: inline-block;
    background: rgba(228, 103, 59, 0.94);
    color: #FFFFFF;
    font-size: 11.5px;
    font-weight: 800;
    letter-spacing: 0.11em;
    text-transform: uppercase;
    padding: 6px 14px;
    border-radius: 6px;
    margin-bottom: 15px;
}}
.hero h1 {{
    font-size: 32px;
    font-weight: 800;
    line-height: 1.15;
    letter-spacing: -0.02em;
    margin-bottom: 12px;
}}
.hero .hl-num {{
    color: #F7C59F;
}}
.hero .hl-italic {{
    font-family: 'Georgia', 'Palatino Linotype', 'Cambria', serif;
    font-style: italic;
    font-weight: 400;
    color: #F6AD7B;
    border-bottom: 2px solid rgba(246, 173, 123, 0.55);
}}
.hero p {{
    font-family: 'Georgia', 'Cambria', serif;
    font-style: italic;
    font-size: 16px;
    line-height: 1.44;
    color: rgba(255, 250, 245, 0.90);
    max-width: 620px;
}}
.item {{
    background: #FFFFFF;
    border: 1px solid #EAE2D7;
    border-radius: 16px;
    padding: 22px 24px;
    margin-bottom: 16px;
    page-break-inside: avoid;
}}
.item-head {{
    display: flex;
    align-items: flex-start;
    gap: 16px;
    margin-bottom: 14px;
}}
.num {{
    font-family: 'Georgia', 'Palatino Linotype', serif;
    font-style: italic;
    font-size: 30px;
    font-weight: 400;
    line-height: 1.0;
    color: #D95D39;
    flex-shrink: 0;
    padding-top: 2px;
}}
.item h2 {{
    font-family: 'Georgia', 'Cambria', serif;
    font-size: 20px;
    font-weight: 700;
    line-height: 1.24;
    color: #18181B;
    margin-bottom: 4px;
}}
.tip {{
    font-family: 'Georgia', 'Cambria', serif;
    font-style: italic;
    font-size: 14.5px;
    line-height: 1.38;
    color: #6B655E;
}}
.prompt-wrap {{
    background: #F7F3EC;
    border-left: 3px solid #D95D39;
    border-radius: 10px;
    padding: 14px 18px;
}}
.prompt {{
    font-family: 'Inter', 'Segoe UI', 'Roboto', sans-serif;
    font-size: 14px;
    line-height: 1.54;
    color: #242429;
    white-space: pre-wrap;
    word-break: break-word;
}}
.ph {{
    background: #FCE6DA;
    color: #9A3412;
    font-weight: 600;
    padding: 1px 6px;
    border-radius: 5px;
}}
.footer {{
    margin-top: 20px;
    text-align: center;
    font-family: 'Georgia', 'Cambria', serif;
    font-style: italic;
    font-size: 14px;
    color: #6B655E;
    padding: 14px;
    page-break-inside: avoid;
}}
.footer a {{
    font-family: 'Inter', 'Segoe UI', sans-serif;
    font-style: normal;
    color: #D95D39;
    font-weight: 700;
    text-decoration: none;
}}
</style>
</head>
<body>
    <header class="hero">
        <div class="hero-tag">{_esc(BRAND_NAME)} • Гайд практика</div>
        <h1>{styled_title}</h1>
        <p>{_esc(intro or subtitle)}</p>
    </header>
    {"".join(cards_html)}
    <footer class="footer">
        {_esc(BRAND_NAME)} ·
        <a href="{_esc(TELEGRAM_URL)}">Telegram {_esc(TELEGRAM_CHANNEL)}</a> ·
        <a href="{_esc(dzen_url)}">Дзен</a> ·
        <a href="{_esc(VK_URL)}">ВКонтакте</a>
    </footer>
</body>
</html>"""


def build_pdf_from_markdown_pack(
    md_path: Path | str,
    output_pdf: Path | str,
    *,
    banner_image_path: Path | str | None = None,
) -> tuple[Path, str, list[str]]:
    """Convert a Markdown prompt pack into an expressive, mobile-first PDF guide."""
    source = Path(md_path)
    title, intro, sections = parse_markdown_pack_to_sections(source)
    html_str = build_pdf_guide_html(title, intro, sections, banner_image_path=banner_image_path)
    pdf_path = render_html_to_pdf(html_str, output_pdf)
    headings = [re.sub(r"^\d+\.\s*", "", s.get("heading", "")).strip() for s in sections[:4]]
    return pdf_path, title, headings


def build_pdf_from_guide_dict(
    guide: dict[str, Any],
    output_pdf: Path | str,
    *,
    banner_image_path: Path | str | None = None,
) -> Path:
    """Build an expressive visual PDF guide directly from structured editorial JSON."""
    html_str = build_pdf_guide_html(
        title=str(guide.get("title") or f"Подборка промптов {BRAND_NAME}"),
        intro=str(guide.get("intro") or ""),
        sections=list(guide.get("sections") or []),
        subtitle=str(guide.get("subtitle") or "Рабочие шаблоны для копирования за секунду"),
        banner_image_path=banner_image_path or guide.get("banner_image_path"),
        dzen_url=str(guide.get("dzen_url") or DZEN_URL),
    )
    return render_html_to_pdf(html_str, output_pdf)
