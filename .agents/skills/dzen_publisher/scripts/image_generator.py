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


def generate_cover_image(
    article_title_or_prompt: str,
    topic_keyword: str = "technology",
    filename_prefix: str = "cover",
    *,
    use_remote_apis: bool = True,
    require_vision_llm: bool = False,
    vision_fn: Optional[VisionCallable] = None,
    http_session: Any | None = None,
) -> Path:
    """
    Генератор 16:9 редакционных обложек для Дзена через neuro_core.ArtDirector
    (Cloudflare FLUX.1 -> HF -> Gemini Imagen -> локальная HTML/CSS карточка Linear/Vercel)
    с обязательной Vision-проверкой. Строго без водяных знаков и негативных префиксов.
    """
    print(f"Генерация 16:9 обложки для Дзена: '{article_title_or_prompt[:60]}...'")
    clean_prompt = build_clean_flux_prompt(f"{article_title_or_prompt} ({topic_keyword})")
    seed = random.randint(1, 1000000)
    output_path = config.IMAGE_DIR / f"{filename_prefix}_{seed}.png"

    director = ArtDirector(http_session=http_session, vision_fn=vision_fn)
    path, backend = director.generate_16x9_cover(
        clean_prompt,
        output_path,
        title_fallback=article_title_or_prompt[:80] or "НейроСети 2026",
        subtitle_fallback="Практический разбор и рабочие промпты",
        use_remote_apis=use_remote_apis,
        require_vision_llm=require_vision_llm,
    )
    print(f"✅ Обложка Дзена готова ({backend}): {path}")
    return path


def generate_and_download_image(
    prompt_or_title: str,
    filename_prefix: str = "dzen_cover",
    topic_keyword: str = "technology",
    *,
    use_remote_apis: bool = True,
    require_vision_llm: bool = False,
    vision_fn: Optional[VisionCallable] = None,
    http_session: Any | None = None,
) -> Path:
    """Совместимый интерфейс для вызова из main.py и тестов."""
    return generate_cover_image(
        prompt_or_title,
        topic_keyword=topic_keyword,
        filename_prefix=filename_prefix,
        use_remote_apis=use_remote_apis,
        require_vision_llm=require_vision_llm,
        vision_fn=vision_fn,
        http_session=http_session,
    )


def generate_article_visuals(
    article_data: dict[str, Any],
    *,
    output_dir: Optional[Path] = None,
    use_remote_apis: bool = True,
    require_vision_llm: bool = False,
    vision_fn: Optional[VisionCallable] = None,
    http_session: Any | None = None,
) -> tuple[Path, list[Path]]:
    """
    Генерирует полный комплект визуалов для статьи Дзена (2–3 штуки):
    обложку 16:9 (cover_path) + 1–2 встроенные схемы/сравнения (inline_images).
    """
    target_dir = Path(output_dir) if output_dir else config.IMAGE_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    title = str(article_data.get("title") or "НейроСети 2026").strip()
    raw_visuals = article_data.get("visuals") or []
    visual_specs: list[VisualSpec] = []
    for item in raw_visuals:
        if isinstance(item, VisualSpec):
            visual_specs.append(item)
        elif isinstance(item, dict):
            try:
                visual_specs.append(VisualSpec.model_validate(item))
            except Exception:
                continue

    if not visual_specs:
        visual_specs = [
            VisualSpec(
                kind=VisualKind.DZEN_COVER,
                title=title,
                subtitle="Практический разбор и рабочие промпты",
                badge="НейроСети 2026 • dzen.ru/neuro_hacks_ai",
                theme=ThemeMode.DARK,
                flux_scene=build_clean_flux_prompt(str(article_data.get("image_prompt") or title)),
                width=1280,
                height=720,
            ),
            VisualSpec(
                kind=VisualKind.DZEN_DIAGRAM,
                title="Схема внедрения по шагам",
                subtitle="Пошаговый пайплайн",
                badge="НейроСети 2026 • dzen.ru/neuro_hacks_ai",
                steps=[
                    "1. Подготовка данных и ограничений задачи",
                    "2. Настройка системного промпта и модели",
                    "3. Валидация выхода и перенос в процесс",
                ],
                theme=ThemeMode.LIGHT,
                width=1280,
                height=720,
            ),
            VisualSpec(
                kind=VisualKind.FLUX_PHOTO,
                title="Практический сценарий",
                subtitle="Разбор инструмента в работе",
                badge="НейроСети 2026 • dzen.ru/neuro_hacks_ai",
                flux_scene=build_clean_flux_prompt(
                    f"{article_data.get('image_prompt') or title}, close-up architectural desk workflow details, soft natural daylight"
                ),
                theme=ThemeMode.DARK,
                width=1280,
                height=720,
            ),
            VisualSpec(
                kind=VisualKind.DZEN_DIAGRAM,
                title="Чек-лист проверки результата",
                subtitle="Контроль качества на практике",
                badge="НейроСети 2026 • dzen.ru/neuro_hacks_ai",
                steps=[
                    "Вход: фиксируем контекст и формат вывода",
                    "Обработка: применяем рабочий промпт-шаблон",
                    "Контроль: проверяем факты и точность",
                ],
                theme=ThemeMode.DARK,
                width=1280,
                height=720,
            ),
        ]

    # Гарантируем от 2 до 4 визуалов на статью (обложка + до 3 встроенных по тексту)
    if len(visual_specs) < 2:
        visual_specs.append(
            VisualSpec(
                kind=VisualKind.DZEN_DIAGRAM,
                title="Ключевой алгоритм работы",
                subtitle="Пошаговая схема для практики",
                badge="НейроСети 2026 • dzen.ru/neuro_hacks_ai",
                steps=[
                    "Вход: задача и контекст",
                    "Обработка: промпт-шаблон",
                    "Контроль: проверка фактов и формата",
                ],
                theme=ThemeMode.LIGHT,
                width=1280,
                height=720,
            )
        )
    visual_specs = visual_specs[:4]

    draft = EditorialDraft(
        channel=ChannelType.DZEN,
        title=title,
        body=str(article_data.get("content") or ""),
        image_prompt=build_clean_flux_prompt(str(article_data.get("image_prompt") or title)),
        visuals=visual_specs,
    )

    director = ArtDirector(http_session=http_session, vision_fn=vision_fn)
    paths = director.generate_visuals_for_draft(
        draft,
        target_dir,
        use_remote_apis=use_remote_apis,
        require_vision_llm=require_vision_llm,
    )
    cover_path = paths[0]
    inline_images = paths[1:]
    print(f"✅ Комплект визуалов Дзена готов: обложка={cover_path.name}, встроенных={len(inline_images)}")
    return cover_path, inline_images
