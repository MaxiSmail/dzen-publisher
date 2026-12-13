import random
import sys
from pathlib import Path
from typing import Any, Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

import config  # noqa: E402
from neuro_core.art_director import ArtDirector, build_clean_flux_prompt  # noqa: E402
from neuro_core.models import ThemeMode, VisualKind, VisualSpec  # noqa: E402
from neuro_core.vision_gate import VisionCallable  # noqa: E402


def generate_branded_card(
    title: str,
    *,
    subtitle: str = "Практический разбор и шаблоны",
    steps: Optional[list[str]] = None,
    code_snippet: str = "",
    footer_cta: str = "Промпты и разборы — @neuro_tech2026",
    theme: ThemeMode = ThemeMode.DARK,
    require_vision_llm: bool = False,
    vision_fn: Optional[VisionCallable] = None,
) -> tuple[Path, str]:
    """Рендерит фирменную карточку Telegram 1200x675 в стиле Linear/Vercel и проверяет её Vision Gate."""
    seed = random.randint(1, 1000000)
    output_path = config.IMAGE_DIR / f"tg_card_{seed}.png"
    spec = VisualSpec(
        kind=VisualKind.TG_CARD,
        title=title or "НейроСети 2026",
        subtitle=subtitle,
        badge=f"НейроСети 2026 • {config.TELEGRAM_CHANNEL}",
        theme=theme,
        steps=steps or [
            "Подготовьте контекст и ограничения задачи",
            "Примените готовый промпт из карточки",
            "Проверьте выход перед запуском в работу",
        ],
        code_snippet=code_snippet,
        footer_cta=footer_cta,
        width=1200,
        height=675,
    )
    director = ArtDirector(vision_fn=vision_fn)
    path = director.render_card(spec, output_path, require_vision_llm=require_vision_llm)
    print(f"✅ Фирменная карточка Telegram готова: {path}")
    return path, "design-system-tg-card"


def generate_image(
    prompt: str,
    topic_keyword: str = "technology",
    *,
    title: str = "",
    visuals: Optional[list[dict[str, Any] | VisualSpec]] = None,
    prefer_card: bool = False,
    use_remote_apis: bool = True,
    require_vision_llm: bool = False,
    vision_fn: Optional[VisionCallable] = None,
    http_session: Any | None = None,
) -> tuple[Path, str]:
    """
    Генератор визуалов для Telegram через neuro_core.ArtDirector:
    - При наличии specs `tg_card` или `prefer_card=True` рендерит фирменную карточку 1200x675.
    - Иначе генерирует чистую 16:9 иллюстрацию (CF FLUX.1 -> HF -> Gemini Imagen -> локальная HTML-карточка fallback).
    - Строго без водяных знаков, без негативных префиксов и с обязательной Vision-проверкой.
    """
    director = ArtDirector(http_session=http_session, vision_fn=vision_fn)

    if prefer_card:
        return generate_branded_card(
            title or prompt[:70],
            subtitle="Практический материал • 2026",
            require_vision_llm=require_vision_llm,
            vision_fn=vision_fn,
        )

    if visuals:
        for raw_spec in visuals:
            try:
                spec = raw_spec if isinstance(raw_spec, VisualSpec) else VisualSpec.model_validate(raw_spec)
            except Exception:
                continue
            if spec.kind == VisualKind.TG_CARD:
                seed = random.randint(1, 1000000)
                out = config.IMAGE_DIR / f"tg_card_{seed}.png"
                path = director.render_card(spec, out, require_vision_llm=require_vision_llm)
                return path, "design-system-tg-card"

    clean_prompt = build_clean_flux_prompt(f"{prompt} ({topic_keyword})")
    seed = random.randint(1, 1000000)
    output_path = config.IMAGE_DIR / f"tg_post_{seed}.png"
    path, backend = director.generate_16x9_cover(
        clean_prompt,
        output_path,
        title_fallback=title or prompt[:70] or "НейроСети 2026",
        subtitle_fallback="Практика ИИ и автоматизации",
        use_remote_apis=use_remote_apis,
        require_vision_llm=require_vision_llm,
    )
    print(f"✅ Обложка Telegram готова ({backend}): {path}")
    return path, backend
