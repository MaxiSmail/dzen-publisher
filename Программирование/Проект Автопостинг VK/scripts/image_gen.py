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
from neuro_core.models import ChannelType, EditorialDraft, ThemeMode, VisualKind, VisualSpec  # noqa: E402
from neuro_core.vision_gate import VisionCallable  # noqa: E402


def generate_image(
    prompt: str,
    topic_keyword: str = "editorial",
    *,
    title: str = "",
    use_remote_apis: bool = True,
    require_vision_llm: bool = False,
    vision_fn: Optional[VisionCallable] = None,
    http_session: Any | None = None,
    square: bool = True,
) -> tuple[Path, str]:
    """Генератор журнальной обложки для ВКонтакте (Leonardo Lucid Origin / FLUX.2 Dev + Vision Gate)."""
    print(f"Генерация журнальной обложки для VK: '{prompt[:60]}...'")
    clean_prompt = build_clean_flux_prompt(prompt)
    seed = random.randint(1, 1000000)
    output_path = config.IMAGE_DIR / f"vk_post_{seed}.png"
    target_size = (1080, 1080) if square else (1280, 720)

    director = ArtDirector(http_session=http_session, vision_fn=vision_fn)
    path, backend = director.generate_16x9_cover(
        clean_prompt,
        output_path,
        title_fallback=title or prompt[:70] or BRAND_NAME,
        subtitle_fallback="",
        use_remote_apis=use_remote_apis,
        require_vision_llm=require_vision_llm,
        target_size=target_size,
    )
    print(f"✅ Обложка VK готова ({backend}): {path}")
    return path, backend


def generate_carousel_images(
    post_data: dict[str, Any],
    *,
    output_dir: Optional[Path] = None,
    use_remote_apis: bool = True,
    require_vision_llm: bool = False,
    vision_fn: Optional[VisionCallable] = None,
) -> list[Path]:
    """
    Рендерит визуалы VK в зависимости от формата выпуска:
    - single_image: 1 сильная квадратная журнальная иллюстрация 1080x1080 (Leonardo / FLUX.2 Dev).
    - carousel: 1 журнальная иллюстрация + 2 воздушных слайда в стиле Т—Ж (без шаблонов и обрубков).
    """
    target_dir = Path(output_dir) if output_dir else config.IMAGE_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    title = str(post_data.get("title") or BRAND_NAME).strip()
    image_prompt = str(post_data.get("image_prompt") or "").strip()
    post_format = str(post_data.get("post_format") or "carousel")
    raw_visuals = post_data.get("visuals") or []

    flux_specs: list[VisualSpec] = []
    carousel_specs: list[VisualSpec] = []

    for item in raw_visuals:
        try:
            spec = item if isinstance(item, VisualSpec) else VisualSpec.model_validate(item)
            if spec.kind in (VisualKind.FLUX_PHOTO, VisualKind.DZEN_COVER) and not flux_specs:
                flux_specs.append(
                    spec.model_copy(
                        update={
                            "kind": VisualKind.FLUX_PHOTO,
                            "flux_scene": spec.flux_scene or image_prompt,
                            "width": 1080,
                            "height": 1080,
                        }
                    )
                )
            elif spec.kind == VisualKind.VK_CAROUSEL:
                carousel_specs.append(spec.model_copy(update={"width": 1080, "height": 1080}))
        except Exception:
            continue

    if not flux_specs and use_remote_apis and image_prompt:
        flux_specs.append(
            VisualSpec(
                kind=VisualKind.FLUX_PHOTO,
                title=title,
                badge=BRAND_NAME,
                flux_scene=image_prompt,
                theme=ThemeMode.LIGHT,
                width=1080,
                height=1080,
            )
        )

    if post_format == "single_image":
        specs = flux_specs[:1]
    else:
        if len(carousel_specs) < 2:
            carousel_specs = [
                VisualSpec(
                    kind=VisualKind.VK_CAROUSEL,
                    title=title,
                    subtitle="Главное за 30 секунд",
                    badge=BRAND_NAME,
                    bullets=[
                        "Живой рабочий сценарий без лишней теории",
                        "Честные плюсы и реальные ограничения",
                        "Готовый шаблон, который работает с первого раза",
                    ],
                    slide_index=1,
                    slide_total=2,
                    theme=ThemeMode.LIGHT,
                    width=1080,
                    height=1080,
                ),
                VisualSpec(
                    kind=VisualKind.VK_CAROUSEL,
                    title="Полный разбор и промпты",
                    subtitle="Материалы по этой теме",
                    badge=BRAND_NAME,
                    bullets=[
                        "Готовый промпт в 1 клик и разборы — Telegram @neuro_tech2026",
                        "Подробная статья с примерами — Дзен dzen.ru/neuro_hacks_ai",
                    ],
                    footer_cta="Telegram: @neuro_tech2026",
                    slide_index=2,
                    slide_total=2,
                    theme=ThemeMode.DARK,
                    width=1080,
                    height=1080,
                ),
            ]

        max_cards = 3 - len(flux_specs)
        carousel_specs = carousel_specs[:max(max_cards, 2)]
        total_cards = len(carousel_specs)
        carousel_specs = [
            s.model_copy(update={"slide_index": idx, "slide_total": total_cards, "badge": BRAND_NAME})
            for idx, s in enumerate(carousel_specs, start=1)
        ]
        specs = [*flux_specs, *carousel_specs][:4]

    draft = EditorialDraft(
        channel=ChannelType.VK,
        title=title,
        body=str(post_data.get("formatted_text") or ""),
        image_prompt=image_prompt,
        visuals=specs,
    )
    director = ArtDirector(vision_fn=vision_fn)
    paths = director.generate_visuals_for_draft(
        draft,
        target_dir,
        use_remote_apis=use_remote_apis,
        require_vision_llm=require_vision_llm,
    )
    print(f"✅ Сгенерированы визуалы VK ({post_format}): {len(paths)} шт.")
    return paths
