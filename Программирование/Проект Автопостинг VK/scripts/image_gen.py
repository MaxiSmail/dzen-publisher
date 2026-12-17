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
from neuro_core.models import ChannelType, EditorialDraft, ThemeMode, VisualKind, VisualSpec  # noqa: E402
from neuro_core.vision_gate import VisionCallable  # noqa: E402


def generate_image(
    prompt: str,
    topic_keyword: str = "technology",
    *,
    title: str = "",
    use_remote_apis: bool = True,
    require_vision_llm: bool = False,
    vision_fn: Optional[VisionCallable] = None,
    http_session: Any | None = None,
) -> tuple[Path, str]:
    """
    Генератор 16:9 обложек для ВКонтакте через neuro_core.ArtDirector
    (Cloudflare FLUX.1 -> HF -> Gemini Imagen -> локальная HTML-карточка fallback)
    с обязательной Vision-проверкой. Строго без водяных знаков и негативных префиксов.
    """
    print(f"Генерация обложки для VK: '{prompt[:60]}...'")
    clean_prompt = build_clean_flux_prompt(f"{prompt} ({topic_keyword})")
    seed = random.randint(1, 1000000)
    output_path = config.IMAGE_DIR / f"vk_post_{seed}.png"

    director = ArtDirector(http_session=http_session, vision_fn=vision_fn)
    path, backend = director.generate_16x9_cover(
        clean_prompt,
        output_path,
        title_fallback=title or prompt[:70] or "НейроСети 2026",
        subtitle_fallback="Практика ИИ и автоматизации • VK",
        use_remote_apis=use_remote_apis,
        require_vision_llm=require_vision_llm,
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
    Рендерит серию визуалов VK (до 4 шт. 1080x1080): тематическая FLUX-иллюстрация + слайды карусели
    в стиле Linear/Vercel/Habr Pro через neuro_core.ArtDirector + Vision Gate.
    """
    target_dir = Path(output_dir) if output_dir else config.IMAGE_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    title = str(post_data.get("title") or "НейроСети 2026").strip()
    image_prompt = str(post_data.get("image_prompt") or "").strip()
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
                subtitle="Тематическая иллюстрация",
                badge="НейроСети 2026 • vk.com/neuro_tech2026",
                flux_scene=image_prompt,
                theme=ThemeMode.DARK,
                width=1080,
                height=1080,
            )
        )

    if len(carousel_specs) < 2:
        carousel_specs = [
            VisualSpec(
                kind=VisualKind.VK_CAROUSEL,
                title=title,
                subtitle="Практический разбор инструмента",
                badge="НейроСети 2026 • vk.com/neuro_tech2026",
                bullets=[
                    "Реальные сценарии для работы и бизнеса",
                    "Пошаговая схема внедрения",
                    "Проверенный промпт без воды",
                ],
                slide_index=1,
                slide_total=3,
                theme=ThemeMode.DARK,
                width=1080,
                height=1080,
            ),
            VisualSpec(
                kind=VisualKind.VK_CAROUSEL,
                title="Алгоритм настройки",
                subtitle="Три шага к стабильному результату",
                badge="НейроСети 2026 • vk.com/neuro_tech2026",
                steps=[
                    "Сформулируйте роль, контекст и ограничения выхода",
                    "Перенесите промпт-шаблон в рабочий пайплайн",
                    "Проверьте факты и формат перед публикацией",
                ],
                slide_index=2,
                slide_total=3,
                theme=ThemeMode.LIGHT,
                width=1080,
                height=1080,
            ),
            VisualSpec(
                kind=VisualKind.VK_CAROUSEL,
                title="Шпаргалки, файлы и видео",
                subtitle="Дополнительные материалы канала",
                badge="НейроСети 2026 • vk.com/neuro_tech2026",
                bullets=[
                    "Документы с готовыми промптами и короткие видео — в Telegram @neuro_tech2026",
                    "Подробные статьи и схемы — в Дзене dzen.ru/neuro_hacks_ai",
                ],
                footer_cta="Плюшки и видео — t.me/neuro_tech2026",
                slide_index=3,
                slide_total=3,
                theme=ThemeMode.DARK,
                width=1080,
                height=1080,
            ),
        ]

    max_cards = 4 - len(flux_specs)
    carousel_specs = carousel_specs[:max_cards]
    total_cards = len(carousel_specs)
    carousel_specs = [
        s.model_copy(update={"slide_index": idx, "slide_total": total_cards})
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
    print(f"✅ Сгенерирована карусель VK: {len(paths)} слайд(ов)")
    return paths
