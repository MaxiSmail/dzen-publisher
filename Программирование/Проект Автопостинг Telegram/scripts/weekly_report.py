import os
import sys
from typing import Optional

import requests

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

import config  # noqa: E402
import analytics  # noqa: E402
from neuro_core.topic_memory import TopicMemory  # noqa: E402


def build_weekly_report_text(
    *,
    history: Optional[list] = None,
    topic_memory: Optional[TopicMemory] = None,
    now_ts: Optional[int] = None,
) -> str:
    """Собирает еженедельный СММ-отчёт строго из реальных метрик и динамических рекомендаций."""
    insights = analytics.compute_weekly_insights(
        history,
        topic_memory=topic_memory,
        now_ts=now_ts,
    )

    top_tags = insights["top_tags"]
    top_tags_str = ", ".join(f"#{t[0]} ({t[1]})" for t in top_tags) if top_tags else "Пока недостаточно данных"
    recs_block = "\n".join(
        f"{idx}. {rec}" for idx, rec in enumerate(insights["recommendations"], start=1)
    )

    return (
        f"📊 <b>ЕЖЕНЕДЕЛЬНЫЙ ОТЧЁТ КАНАЛА {config.TELEGRAM_CHANNEL}</b>\n\n"
        f"📈 <b>Метрики за 7 дней и всего:</b>\n"
        f"• Постов за неделю: <b>{insights['weekly_posts']} / {insights['target_weekly_posts']}</b> "
        f"({insights['cadence_adherence_pct']}%)\n"
        f"• Всего публикаций в истории: <b>{insights['total_posts']}</b>\n"
        f"• Топ теги: <b>{top_tags_str}</b>\n"
        f"• Записей в памяти тем (Dzen+TG+VK): <b>{insights['memory_records_total']}</b>\n\n"
        f"🎯 <b>Динамические рекомендации по данным недели:</b>\n"
        f"{recs_block}\n\n"
        f"📌 <i>Канал: {config.TELEGRAM_URL} | Дзен: {config.DZEN_URL} | Контакт: {config.TELEGRAM_CONTACT}</i>"
    )


def generate_and_send_weekly_report() -> bool:
    print("=" * 60)
    print("ГЕНЕРАЦИЯ ЕЖЕНЕДЕЛЬНОГО СММ-ОТЧЕТА ДЛЯ ВЛАДЕЛЬЦА")
    print("=" * 60)

    report_text = build_weekly_report_text()

    bot_token = config.TELEGRAM_BOT_TOKEN
    admin_id = config.TELEGRAM_ADMIN_CHAT_ID

    if not bot_token or not admin_id:
        print("Ошибка: Не задан токен бота или TELEGRAM_ADMIN_CHAT_ID.")
        return False

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    proxy_url = os.getenv("TELEGRAM_PROXY_URL")
    proxies = {"http": proxy_url, "https": proxy_url} if proxy_url else None

    try:
        res = requests.post(
            url,
            json={"chat_id": admin_id, "text": report_text, "parse_mode": "HTML"},
            timeout=20,
            proxies=proxies,
        )
        if res.status_code == 200:
            print("Еженедельный СММ-отчет успешно доставлен владельцу!")
            return True
        print(f"Ошибка доставки отчета: {res.status_code} - {res.text}")
        return False
    except Exception as e:
        print(f"Ошибка при отправке отчета: {e}")
        return False


if __name__ == "__main__":
    generate_and_send_weekly_report()
