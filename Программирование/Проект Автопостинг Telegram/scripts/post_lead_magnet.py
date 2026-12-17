import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

import config  # noqa: E402
import image_gen  # noqa: E402
import publisher  # noqa: E402
from neuro_core.validator import check_no_closing_question, check_telegram_html_budget  # noqa: E402


def build_lead_magnet_payload() -> tuple[str, dict]:
    """Формирует текст закреплённого навигационного поста канала (<= 1024 симв., без вопросов и без ссылок на ботов)."""
    text = (
        "🎁 <b>Шпаргалки, промпты и видео «НейроСети 2026» — прямо в этом канале</b>\n\n"
        "В канале регулярно выходят файлы-шпаргалки и короткие видео-разборы по 4 направлениям:\n"
        "• <b>01. Агенты и автоматизация:</b> пайплайны n8n, API, строгий JSON и retry-логика.\n"
        "• <b>02. Код и архитектура:</b> аудит, рефакторинг и генерация автотестов.\n"
        "• <b>03. Бизнес и аналитика:</b> КП, разбор воронок и техзадания.\n"
        "• <b>04. Экспертная редакция:</b> фактчекинг и адаптация лонгридов.\n\n"
        "Все документы и видео публикуются прямо в ленте @neuro_tech2026, а подробные лонгриды — в Дзене.\n\n"
        f'📖 <a href="{config.DZEN_URL}">Полные статьи в Дзене</a> | '
        f'📩 Сотрудничество: {config.TELEGRAM_CONTACT}'
    )
    violations = check_telegram_html_budget(text, max_len=config.CAPTION_MAX_LEN)
    violations.extend(check_no_closing_question(text))
    if violations:
        raise ValueError(f"Нарушение инвариантов лид-магнита: {violations}")

    markup = publisher.build_bot_reply_markup(
        button_text="📖 Подробные статьи в Дзене",
        url=config.DZEN_URL,
    )
    return text, markup


def publish_lead_magnet_post(
    *,
    require_vision_llm: bool = False,
) -> bool:
    print("=" * 60)
    print("ПУБЛИКАЦИЯ ЗАКРЕПЛЕННОГО ЛИД-МАГНИТА ДЛЯ РОСТА ПОДПИСЧИКОВ")
    print("=" * 60)

    lead_magnet_text, reply_markup = build_lead_magnet_payload()

    print("Генерация брендированной карточки для Лид-Магнита...")
    image_path, _backend = image_gen.generate_branded_card(
        "Библиотека промптов 2026",
        subtitle="4 практических пака для специалистов и бизнеса",
        steps=[
            "01. ИИ-агенты, n8n и автоматизация API",
            "02. Код-ревью, тесты и архитектура",
            "03. Бизнес-аналитика, КП и редакция",
        ],
        code_snippet=f"t.me/{config.BOT_USERNAME}?start=prompts2026",
        footer_cta="Доступ автоматически после подписки на @neuro_tech2026",
        require_vision_llm=require_vision_llm,
    )

    print("Отправка Лид-Магнита в Telegram-канал единым sendPhoto...")
    success = publisher.publish_to_telegram(
        lead_magnet_text,
        image_path,
        reply_markup=reply_markup,
    )

    if success:
        print("Лид-Магнит успешно опубликован! Зайдите в канал и ЗАКРЕПИТЕ этот пост.")
    else:
        print("Ошибка публикации Лид-Магнита.")
    return success


if __name__ == "__main__":
    publish_lead_magnet_post()
