"""CLI generator for local reference samples (Dzen, VK, TG, 9:16 Video) + Vision QA."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from neuro_core.art_director import ArtDirector
from neuro_core.config_shared import (
    BRAND_NAME,
    TELEGRAM_CHANNEL,
    TELEGRAM_LEAD_BOT_URL,
    TELEGRAM_URL,
    VK_HANDLE,
)
from neuro_core.models import (
    ChannelType,
    EditorialDraft,
    ScoutItem,
    ThemeMode,
    VisualKind,
    VisualSpec,
)
from neuro_core.scout import Scout
from neuro_core.topic_memory import TopicMemory
from neuro_core.validator import assemble_telegram_caption, validate_draft
from neuro_core.video_engine import build_default_video_script, render_vertical_video
from neuro_core.vision_gate import verify_visual


def _build_reference_scout_item() -> ScoutItem:
    return ScoutItem(
        title="Model Context Protocol (MCP) 2026: единый стандарт подключения ИИ-агентов к базам и API",
        url="https://github.com/modelcontextprotocol/specification",
        source="github",
        summary=(
            "Открытый протокол MCP позволяет подключать локальные и облачные LLM к CRM, "
            "SQL-базам и репозиториям кода без написания одноразовых интеграций."
        ),
        facts=[
            "MCP стандартизирует обмен контекстом и вызов инструментов между LLM-клиентом и локальными серверами.",
            "Поддерживает разделение прав доступа (read-only схемы против мутирующих инструментов).",
            "Работает с Claude, Gemini-клиентами, IDE и Python-агентами через единый JSON-RPC контракт.",
        ],
        keywords=["mcp", "agents", "automation", "api", "llm", "python"],
        published_at="2026-12-12T10:00:00Z",
        language="ru",
    )


def _build_sample_dzen_draft(item: ScoutItem) -> EditorialDraft:
    body = (
        "Большинство корпоративных ИИ-ассистентов застревают на этапе прототипа по одной причине: "
        "каждую связку с CRM, базой знаний или складом приходится писать с нуля под конкретную модель. "
        "В 2026 году эту проблему решает Model Context Protocol (MCP) — открытый стандарт подключения "
        "инструментов к языковым моделям через единый JSON-RPC контракт.\n\n"
        "## Зачем бизнесу и инженерам нужен MCP\n\n"
        "Раньше смена модели с одной на другую означала переписывание всех функций tool-calling. "
        "С MCP вы поднимаете один лёгкий сервер-коннектор над своей PostgreSQL-базой, Notion или 1С, "
        "а подключать к нему можно любой совместимый клиент: от десктопной IDE до автономного ночного скрипта.\n\n"
        "Главное преимущество для продакшена — строгий контроль прав. Вы сами описываете JSON-схему "
        "входных параметров и разделяете инструменты на безопасные запросы чтения и операции записи "
        "с обязательным подтверждением человека.\n\n"
        "[[VISUAL_1]]\n\n"
        "## Архитектура рабочего пайплайна за 3 шага\n\n"
        "Чтобы внедрить MCP в реальный отдел аналитики или разработки, достаточно трёх последовательных этапов:\n"
        "1. Выделите 2–3 повторяющихся запроса сотрудников (например, поиск статуса заказа, выгрузка сводки за неделю, проверка регламента).\n"
        "2. Оберните эти запросы в read-only MCP-инструменты с понятным описанием аргументов и жёстким лимитом строк в ответе.\n"
        "3. Подключите клиент с системным промптом, который запрещает модели додумывать цифры при пустом ответе инструмента.\n\n"
        "## Готовый системный промпт для агента аналитики\n\n"
        "[PROMPT]\n"
        "Роль: инженер-аналитик данных.\n"
        "Правила работы с инструментами MCP:\n"
        "1. Перед ответом на вопрос о цифрах или статусах обязательно вызови соответствующий read-only инструмент.\n"
        "2. Если инструмент вернул пустой список или ошибку, сообщи об этом прямо и не подставляй примерные значения.\n"
        "3. Выводи итог в формате: краткий вывод (2 предложения), таблица фактов, следующие шаги.\n"
        "[/PROMPT]\n\n"
        "[[VISUAL_2]]\n\n"
        "## Практический чек-лист безопасности перед запуском\n\n"
        "Перед тем как открывать доступ команде, проверьте четыре базовых ограничения:\n"
        "• Токены доступа хранятся только в переменных окружения MCP-сервера и не передаются в контекст модели.\n"
        "• Для SQL-инструментов подключён пользователь базы с правами строго SELECT.\n"
        "• Любой ответ сервера обрезается до безопасного лимита токенов, чтобы не переполнять контекстное окно.\n"
        "• Все вызовы фиксируются в журнале аудита с временем и идентификатором задачи.\n\n"
        "## Типичные ошибки при старте и как их избежать\n\n"
        "На практике первая версия MCP-интеграции часто замедляет работу агента из-за трёх просчётов:\n"
        "1. Слишком широкие инструменты без фильтров. Если метод возвращает весь список клиентов без пагинации, "
        "модель тратит контекстное окно на лишний JSON и теряет точность.\n"
        "2. Неинформативные сообщения об ошибках. Вместо сухого «500 Internal Error» возвращайте понятную "
        "подсказку: какие поля обязательны и какой формат даты ожидается.\n"
        "3. Отсутствие тестового прогона на фиксированных вопросах. Перед выкладкой прогоните 10 реальных "
        "запросов из отдела продаж и проверьте, что модель вызывает нужный инструмент с первой попытки.\n\n"
        "Такой подход снижает стоимость поддержки интеграций в разы: один коннектор работает сразу для всей "
        "команды, а переход на новую модель занимает минуты вместо недель переработки.\n\n"
        f"Готовые шаблоны системных промптов и чек-листы внедрения доступны в нашем Telegram-канале {TELEGRAM_CHANNEL}: {TELEGRAM_LEAD_BOT_URL}\n\n"
        "Сильная архитектура автоматизации начинается не с выбора самой дорогой модели, а с чистого контракта данных "
        "и воспроизводимых инструментов."
    )
    return EditorialDraft(
        channel=ChannelType.DZEN,
        title="Model Context Protocol (MCP) 2026: как подключать ИИ-агентов к базам данных без костылей",
        body=body,
        assembled_text=body,
        tags=["искусственный_интеллект", "mcp", "автоматизация", "агенты", "промпты"],
        source_url=item.url,
        source_title=item.title,
        keywords=item.keywords,
        image_prompt=(
            "Minimalist Scandinavian engineering studio desk, brushed aluminum laptop displaying clean architectural schema, "
            "printed technical notebook, natural morning window daylight, documentary editorial photography"
        ),
        visuals=[
            VisualSpec(
                kind=VisualKind.DZEN_COVER,
                title="MCP 2026: единый стандарт подключения ИИ к данным",
                subtitle="Архитектура, контроль прав и готовый промпт для продакшена",
                badge=f"{BRAND_NAME} • dzen.ru/neuro_hacks_ai",
                bullets=["JSON-RPC контракт", "Read-only защита", "Промпт для аналитики"],
                theme=ThemeMode.DARK,
                width=1280,
                height=720,
            ),
            VisualSpec(
                kind=VisualKind.DZEN_DIAGRAM,
                title="Схема подключения ИИ-агента через MCP",
                subtitle="Единый шлюз вместо разрозненных интеграций",
                badge=f"{BRAND_NAME} • dzen.ru/neuro_hacks_ai",
                steps=[
                    "Запрос пользователя в LLM-клиенте",
                    "Валидация схемы и вызов MCP-сервера",
                    "Чтение из SQL / CRM с лимитом прав",
                    "Ответ строго по полученным фактам",
                ],
                theme=ThemeMode.LIGHT,
                width=1280,
                height=720,
            ),
            VisualSpec(
                kind=VisualKind.DZEN_COMPARISON,
                title="Сравнение подходов к интеграции ИИ",
                subtitle="Самописные скрипты против стандарта MCP",
                badge=f"{BRAND_NAME} • dzen.ru/neuro_hacks_ai",
                comparison_rows=[
                    ["Критерий", "Обычный function-calling", "MCP-сервер 2026"],
                    ["Перенос между моделями", "Переписывать код", "Подключение без правок"],
                    ["Права доступа к БД", "Часто в общем скрипте", "Изолированный read-only слой"],
                    ["Поддержка в команде", "Сложно масштабировать", "Единый переиспользуемый узел"],
                ],
                theme=ThemeMode.DARK,
                width=1280,
                height=720,
            ),
        ],
    )


def _build_sample_tg_draft(item: ScoutItem) -> EditorialDraft:
    body_html = (
        "<b>⚙️ MCP 2026: подключаем ИИ-агентов к базам без костылей</b>\n\n"
        "Вместо десятка одноразовых скриптов под каждую модель используйте единый JSON-RPC контракт "
        "Model Context Protocol. Один read-only сервер работает сразу с IDE, ботами и аналитикой.\n\n"
        "<b>Рабочий промпт-предохранитель:</b>\n"
        "<code>Перед ответом о цифрах вызови MCP-инструмент. При пустом ответе сообщи об ошибке и не придумывай данные.</code>\n\n"
        "Чёткий контракт данных и изоляция токенов делают автоматизацию воспроизводимой.\n\n"
        "#нейросети #mcp #автоматизация #промпты"
    )
    cta = f'⚡ <a href="{TELEGRAM_URL}">{BRAND_NAME}</a> | 🎁 <a href="{TELEGRAM_LEAD_BOT_URL}">Промпты</a>'
    assembled = assemble_telegram_caption(body_html, source_url=item.url, cta_html=cta)
    return EditorialDraft(
        channel=ChannelType.TELEGRAM,
        title="MCP 2026: подключаем ИИ-агентов к базам без костылей",
        body=body_html,
        assembled_text=assembled,
        tags=["нейросети", "mcp", "автоматизация", "промпты"],
        source_url=item.url,
        source_title=item.title,
        keywords=item.keywords,
        visuals=[
            VisualSpec(
                kind=VisualKind.TG_CARD,
                title="MCP 2026: единый стандарт для ИИ-агентов",
                subtitle="3 шага к безопасной интеграции с БД и CRM",
                badge=f"{BRAND_NAME} • {TELEGRAM_CHANNEL}",
                steps=[
                    "Оберните 2–3 частых запроса в read-only MCP-инструменты",
                    "Храните токены в окружении сервера, а не в промпте",
                    "Запретите модели выдумывать цифры при пустом ответе",
                ],
                code_snippet="MCP Server -> JSON Schema -> Read-Only SQL -> Verified Answer",
                footer_cta=f"Каталог промптов: {TELEGRAM_CHANNEL}",
                theme=ThemeMode.DARK,
                width=1200,
                height=675,
            )
        ],
    )


def _build_sample_vk_draft(item: ScoutItem) -> EditorialDraft:
    body = (
        "MCP 2026: как подключать ИИ к рабочим базам без бесконечных переделок\n\n"
        "Когда компания внедряет ИИ-ассистента, главная боль — хрупкие интеграции. "
        "Сегодня вы пишете коннектор под одну модель, завтра выходит обновление, и всё приходится переписывать.\n\n"
        "Что даёт Model Context Protocol (MCP) на практике:\n"
        "1. Единый стандарт инструментов: один локальный или облачный сервер понимают разные LLM-клиенты и IDE.\n"
        "2. Безопасность по умолчанию: чёткое разделение прав на чтение (SELECT) и операции записи с подтверждением.\n"
        "3. Предсказуемый вывод: строгие JSON-схемы аргументов и ограничение объёма ответа снижают число галлюцинаций.\n\n"
        "Чек-лист перед запуском в команде:\n"
        "• Вынесите ключи доступа и пароли базы строго в переменные окружения MCP-сервера.\n"
        "• Добавьте пагинацию на списочные методы, чтобы не переполнять контекст модели.\n\n"
        "Промпт для агента аналитики:\n"
        "  Роль: инженер данных. Перед ответом на любой вопрос о метриках вызывай read-only инструмент. "
        "Если данных нет — честно фиксируй пропуск без домыслов.\n\n"
        "Такой подход превращает разрозненные тесты нейросетей в надёжный рабочий узел.\n\n"
        f"Готовые паки промптов и схем автоматизации доступны в нашем боте: {TELEGRAM_LEAD_BOT_URL}\n\n"
        "#нейросети #автоматизация #mcp #промпты"
    )
    return EditorialDraft(
        channel=ChannelType.VK,
        title="MCP 2026: подключаем ИИ к рабочим базам без переделок",
        body=body,
        assembled_text=body,
        tags=["нейросети", "автоматизация", "mcp", "промпты"],
        source_url=item.url,
        source_title=item.title,
        keywords=item.keywords,
        poll_question="Как вы сейчас связываете нейросети с рабочими данными?",
        poll_options=[
            "Через готовые MCP-серверы",
            "Самописными API-скриптами",
            "Копирую данные вручную",
            "Только планирую внедрение",
        ],
        visuals=[
            VisualSpec(
                kind=VisualKind.VK_CAROUSEL,
                title="MCP 2026: единый стандарт для ИИ",
                subtitle="Почему одноразовые скрипты уходят в прошлое",
                badge=f"{BRAND_NAME} • {VK_HANDLE}",
                bullets=[
                    "Один коннектор для разных моделей",
                    "Чёткие JSON-схемы вместо угадывания",
                    "Безопасное разделение прав доступа",
                ],
                slide_index=1,
                slide_total=3,
                theme=ThemeMode.DARK,
                width=1080,
                height=1080,
            ),
            VisualSpec(
                kind=VisualKind.VK_CAROUSEL,
                title="3 шага запуска в команде",
                subtitle="Минимальный рабочий контур",
                badge=f"{BRAND_NAME} • {VK_HANDLE}",
                steps=[
                    "Выберите 2–3 частых запроса к CRM или базе",
                    "Выдайте серверу права строго на чтение",
                    "Ограничьте объём возвращаемых строк",
                ],
                slide_index=2,
                slide_total=3,
                theme=ThemeMode.LIGHT,
                width=1080,
                height=1080,
            ),
            VisualSpec(
                kind=VisualKind.VK_CAROUSEL,
                title="Готовый промпт-контроль",
                subtitle="Защита от выдуманных цифр",
                badge=f"{BRAND_NAME} • {VK_HANDLE}",
                code_snippet="Вызови read-only инструмент перед ответом. При пустом отклике сообщи об ошибке.",
                footer_cta=f"Забрать полный пакет промптов: {TELEGRAM_CHANNEL}",
                slide_index=3,
                slide_total=3,
                theme=ThemeMode.DARK,
                width=1080,
                height=1080,
            ),
        ],
    )


def generate_reference_samples(output_dir: Path | str, *, offline: bool = True) -> dict[str, Any]:
    """Generate Dzen, VK, TG, and 9:16 Video reference samples and validate all artifacts."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    memory = TopicMemory(out_dir / "sample_topic_memory.json")
    scout = Scout(topic_memory=memory)
    items = scout.discover(limit=1, sources_override=[_build_reference_scout_item()])
    item = items[0]

    art_director = ArtDirector()
    manifest: dict[str, Any] = {"output_dir": str(out_dir), "offline": offline, "channels": {}}

    # 1. Dzen sample
    dzen_draft = _build_sample_dzen_draft(item)
    dzen_val = validate_draft(dzen_draft)
    if not dzen_val.ok:
        raise RuntimeError(f"Dzen sample failed validation: {dzen_val.violations}")
    dzen_dir = out_dir / "dzen"
    dzen_visuals = art_director.generate_visuals_for_draft(dzen_draft, dzen_dir, use_remote_apis=not offline)
    dzen_json_path = dzen_dir / "dzen_article.json"
    dzen_json_path.write_text(dzen_draft.model_dump_json(indent=2), encoding="utf-8")
    manifest["channels"]["dzen"] = {
        "article_json": str(dzen_json_path),
        "char_count": len(dzen_draft.assembled_text),
        "validation_ok": dzen_val.ok,
        "visuals": [str(p) for p in dzen_visuals],
        "vision_passed": [verify_visual(p).passed for p in dzen_visuals],
    }

    # 2. Telegram sample
    tg_draft = _build_sample_tg_draft(item)
    tg_val = validate_draft(tg_draft)
    if not tg_val.ok:
        raise RuntimeError(f"Telegram sample failed validation: {tg_val.violations}")
    tg_dir = out_dir / "telegram"
    tg_visuals = art_director.generate_visuals_for_draft(tg_draft, tg_dir, use_remote_apis=False)
    tg_json_path = tg_dir / "tg_post.json"
    tg_json_path.write_text(tg_draft.model_dump_json(indent=2), encoding="utf-8")
    manifest["channels"]["telegram"] = {
        "post_json": str(tg_json_path),
        "caption_len": len(tg_draft.assembled_text),
        "validation_ok": tg_val.ok,
        "visuals": [str(p) for p in tg_visuals],
        "vision_passed": [verify_visual(p).passed for p in tg_visuals],
    }

    # 3. VK sample
    vk_draft = _build_sample_vk_draft(item)
    vk_val = validate_draft(vk_draft)
    if not vk_val.ok:
        raise RuntimeError(f"VK sample failed validation: {vk_val.violations}")
    vk_dir = out_dir / "vk"
    vk_visuals = art_director.generate_visuals_for_draft(vk_draft, vk_dir, use_remote_apis=False)
    vk_json_path = vk_dir / "vk_post.json"
    vk_json_path.write_text(vk_draft.model_dump_json(indent=2), encoding="utf-8")
    manifest["channels"]["vk"] = {
        "post_json": str(vk_json_path),
        "char_count": len(vk_draft.assembled_text),
        "validation_ok": vk_val.ok,
        "visuals": [str(p) for p in vk_visuals],
        "vision_passed": [verify_visual(p).passed for p in vk_visuals],
    }

    # 4. Vertical 9:16 video sample
    video_dir = out_dir / "video"
    video_script = build_default_video_script(
        title="MCP 2026: единый стандарт для ИИ-агентов",
        points=[
            "Единый коннектор вместо одноразовых скриптов",
            "Read-only права доступа к базам и CRM",
            "Жёсткий запрет на выдуманные цифры",
        ],
        prompt_snippet="Вызови read-only инструмент перед ответом. При пустом отклике сообщи об ошибке.",
        channel="vk",
    )
    video_meta = render_vertical_video(video_script, video_dir / "neuro_short_9x16.mp4", offline_tts=offline)
    manifest["channels"]["video"] = video_meta

    manifest_path = out_dir / "samples_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest["manifest_path"] = str(manifest_path)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate local reference samples for НейроСети 2026.")
    parser.add_argument("--output-dir", required=True, help="Directory to save generated samples and manifest.")
    parser.add_argument("--offline", action="store_true", help="Skip remote FLUX/TTS APIs and use deterministic local renderers.")
    args = parser.parse_args()
    manifest = generate_reference_samples(args.output_dir, offline=args.offline)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
