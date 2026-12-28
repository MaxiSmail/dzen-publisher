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
from neuro_core.config_shared import BRAND_NAME  # noqa: E402
from neuro_core.models import ThemeMode, VisualKind, VisualSpec  # noqa: E402
from neuro_core.vision_gate import VisionCallable  # noqa: E402


def generate_branded_card(
    title: str,
    *,
    subtitle: str = "",
    steps: Optional[list[str]] = None,
    code_snippet: str = "",
    footer_cta: str = "Промпты и разборы — @neuro_tech2026",
    theme: ThemeMode = ThemeMode.LIGHT,
    require_vision_llm: bool = False,
    vision_fn: Optional[VisionCallable] = None,
) -> tuple[Path, str]:
    """Рендерит воздушную журнальную карточку Telegram 1200x675 (используется как резерв или по явному запросу)."""
    seed = random.randint(1, 1000000)
    output_path = config.IMAGE_DIR / f"tg_card_{seed}.png"
    spec = VisualSpec(
        kind=VisualKind.TG_CARD,
        title=title or BRAND_NAME,
        subtitle=subtitle,
        badge=BRAND_NAME,
        theme=theme,
        steps=steps or [
            "Проверьте инструмент на одной живой рабочей задаче",
            "Сохраните удачный промпт в личную базу",
            "Отсекайте лишнюю воду ещё на этапе формулировки запроса",
        ],
        code_snippet=code_snippet,
        footer_cta=footer_cta,
        width=1200,
        height=675,
    )
    director = ArtDirector(vision_fn=vision_fn)
    path = director.render_card(spec, output_path, require_vision_llm=require_vision_llm)
    print(f"✅ Журнальная карточка Telegram готова: {path}")
    return path, "design-system-tg-card"


def generate_image(
    prompt: str,
    topic_keyword: str = "editorial",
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
    Генератор визуалов для Telegram («НейроСети 2027»):
    - По умолчанию создаёт живую журнальную иллюстрацию (Leonardo Lucid Origin / FLUX.2 Dev + Vision Gate).
    - HTML-карточка рендерится только если явно передано `prefer_card=True` или нет удалённого API.
    """
    director = ArtDirector(http_session=http_session, vision_fn=vision_fn)

    if prefer_card:
        return generate_branded_card(
            title or prompt[:70],
            subtitle="Личная практика ИИ",
            require_vision_llm=require_vision_llm,
            vision_fn=vision_fn,
        )

    scene_prompt = prompt
    if visuals:
        for raw_spec in visuals:
            try:
                spec = raw_spec if isinstance(raw_spec, VisualSpec) else VisualSpec.model_validate(raw_spec)
            except Exception:
                continue
            if spec.flux_scene:
                scene_prompt = spec.flux_scene
                break

    clean_prompt = build_clean_flux_prompt(scene_prompt)
    seed = random.randint(1, 1000000)
    output_path = config.IMAGE_DIR / f"tg_post_{seed}.png"
    path, backend = director.generate_16x9_cover(
        clean_prompt,
        output_path,
        title_fallback=title or prompt[:70] or BRAND_NAME,
        subtitle_fallback="",
        use_remote_apis=use_remote_apis,
        require_vision_llm=require_vision_llm,
    )
    print(f"✅ Журнальная иллюстрация Telegram готова ({backend}): {path}")
    return path, backend
