import base64
import json
import os
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any, Optional

from playwright.sync_api import sync_playwright

import config

CHANNEL_ID = getattr(config, "CHANNEL_ID", "623c51ed88b1104ddc4eb738")
BASE_STUDIO_URL = f"https://dzen.ru/profile/editor/id/{CHANNEL_ID}"


def _extract_subscribers_count(stats_text: str) -> Optional[int]:
    """Извлекает количество подписчиков из текста сводки статистики Дзена."""
    match = re.search(r"(\d+)\s*[—-]\s*все подписчики", stats_text or "", flags=re.IGNORECASE)
    if match:
        return int(match.group(1))
    return None


def _extract_monetization_hours(money_text: str) -> tuple[float, float]:
    """Возвращает (набранные_часы, оставшиеся_часы) до цели 30 ч / 30 дней."""
    text = (money_text or "").replace("\xa0", " ").replace("\u202f", " ")
    rem_match = re.search(r"Ещ[её]\s+(\d+(?:[.,]\d+)?)\s*час", text, flags=re.IGNORECASE)
    if rem_match:
        remaining = float(rem_match.group(1).replace(",", "."))
        earned = max(round(30.0 - remaining, 2), 0.0)
        return earned, round(remaining, 2)

    if "монетизация подключена" in text.lower():
        return 30.0, 0.0
    return 0.0, 30.0


def _extract_top_titles(stats_text: str) -> tuple[list[str], list[str]]:
    """Извлекает заголовки лидеров по подпискам и вовлечению из statistics_summary."""
    sub_drivers: list[str] = []
    engaging: list[str] = []

    section = "none"
    for raw_line in (stats_text or "").splitlines():
        line = raw_line.replace("\xa0", " ").strip()
        if not line:
            continue
        low = line.lower()
        if "принесли больше всего подписчиков" in low:
            section = "subs"
            continue
        if "самые вовлекающие публикации" in low:
            section = "engaging"
            continue
        if "за последние" in low or low in ("подписка", "подписки", "подписок") or line.isdigit():
            continue

        cleaned = re.sub(r"\d+\s*[дмч]$", "", line).strip()
        if len(cleaned) < 12:
            continue
        if section == "subs":
            sub_drivers.append(cleaned)
        elif section == "engaging":
            engaging.append(cleaned)

    return sub_drivers, engaging


def analyze_dzen_metrics(
    stats_text: str,
    money_text: str,
    *,
    history: Optional[list[dict[str, Any]]] = None,
    archive_dir: Optional[Path] = None,
) -> dict[str, Any]:
    """
    Детерминированный разбор реальных метрик Дзена, истории и архива публикаций
    для формирования динамических (не захардкоженных) рекомендаций.
    """
    subs_now = _extract_subscribers_count(stats_text)
    earned_hours, remaining_hours = _extract_monetization_hours(money_text)
    sub_drivers, engaging = _extract_top_titles(stats_text)

    prev_subs: Optional[int] = None
    prev_earned: Optional[float] = None
    if history:
        for item in reversed(history):
            if not isinstance(item, dict):
                continue
            ps = item.get("subscribers_count")
            if ps is None:
                ps = _extract_subscribers_count(str(item.get("statistics_summary") or ""))
            if ps is not None and prev_subs is None:
                prev_subs = int(ps)
            pe = item.get("watch_hours_30d")
            if pe is None:
                pe, _ = _extract_monetization_hours(str(item.get("monetization_summary") or ""))
            if prev_earned is None:
                prev_earned = float(pe)
            if prev_subs is not None and prev_earned is not None:
                break

    sub_delta = (subs_now - prev_subs) if (subs_now is not None and prev_subs is not None) else 0
    hours_delta = round(earned_hours - prev_earned, 2) if prev_earned is not None else 0.0

    # Анализ насыщенности тегов/тем по archive/*.json
    tag_counter: Counter[str] = Counter()
    archived_count = 0
    if archive_dir and Path(archive_dir).is_dir():
        for jf in sorted(Path(archive_dir).glob("post_*.json")):
            try:
                payload = json.loads(jf.read_text(encoding="utf-8"))
                archived_count += 1
                art = payload.get("article") or {}
                for t in art.get("tags") or []:
                    tag_counter[str(t).lower().strip()] += 1
            except Exception:
                continue

    recommendations: list[str] = []

    if subs_now is not None:
        if sub_delta > 0:
            recommendations.append(
                f"Рост аудитории: +{sub_delta} подписчиков (текущая база: {subs_now}). Продолжайте развивать формат статей-лидеров."
            )
        elif subs_now < 20:
            recommendations.append(
                f"Аудитория составляет {subs_now} подписчиков: усиливайте практическую пользу в первом экране и перелинковку на @neuro_tech2026."
            )
        else:
            recommendations.append(
                f"База подписчиков стабильна ({subs_now}, дельта {sub_delta:+d}): тестируйте новые инструменты с пошаговыми схемами."
            )
    else:
        recommendations.append(
            "Сводка подписчиков не распознана в DOM: проверьте актуальность селекторов статистики и опирайтесь на свежие темы из Scout."
        )

    recommendations.append(
        f"Прогресс монетизации (30 ч / 30 дн.): набрано {earned_hours:.1f} ч (изменение {hours_delta:+.1f} ч), осталось {remaining_hours:.1f} ч — делайте упор на глубокие разборы 3500–5000 символов."
    )

    if sub_drivers:
        recommendations.append(
            f"Лучшая конверсия в подписку у материала «{sub_drivers[0][:70]}»: развивайте смежные практические сценарии."
        )
    elif engaging:
        recommendations.append(
            f"Самое высокое вовлечение показала статья «{engaging[0][:70]}»: используйте аналогичную структуру со схемами и промптами."
        )

    if tag_counter:
        saturated_tag, sat_count = tag_counter.most_common(1)[0]
        if sat_count >= 2:
            recommendations.append(
                f"Насыщение темы «{saturated_tag}» в архиве ({sat_count} из {archived_count} публикаций): сместите фокус на свежие прикладные кейсы."
            )

    return {
        "subscribers_count": subs_now,
        "subscribers_delta": sub_delta,
        "watch_hours_30d": earned_hours,
        "remaining_hours_to_monetization": remaining_hours,
        "monetization_progress_pct": round(min((earned_hours / 30.0) * 100.0, 100.0), 1),
        "top_subscriber_drivers": sub_drivers[:5],
        "top_engaging_titles": engaging[:5],
        "published_count": archived_count,
        "recommendations": recommendations,
    }


def collect_analytics() -> dict:
    print("=" * 60)
    print("МОДУЛЬ АНАЛИТИКИ КАНАЛА (ПРЯМОЙ ДОСТУП К МЕТРИКАМ)")
    print("=" * 60)

    session_secret_b64 = os.environ.get("DZEN_SESSION_STATE")
    if not session_secret_b64:
        local_secret_file = config.BASE_DIR / "github_session_secret.txt"
        if local_secret_file.exists():
            print("Обнаружен локальный файл сессии github_session_secret.txt (Multi-PC Fallback)!")
            session_secret_b64 = local_secret_file.read_text(encoding="utf-8").strip()

    storage_state_path = None

    if session_secret_b64:
        try:
            decoded_json = base64.b64decode(session_secret_b64.encode("utf-8")).decode("utf-8")
            storage_state_path = config.BASE_DIR / "temp_storage_state.json"
            with open(storage_state_path, "w", encoding="utf-8") as f:
                f.write(decoded_json)
        except Exception as err:
            print(f"Ошибка декодирования DZEN_SESSION_STATE в аналитике: {err}")

    analytics_log_file = config.BASE_DIR / "analytics_history.json"
    history = []
    if analytics_log_file.exists():
        try:
            with open(analytics_log_file, "r", encoding="utf-8") as f:
                history = json.load(f)
        except Exception:
            history = []

    metrics_data: dict[str, Any] = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "published_count": 0,
        "statistics_summary": "",
        "monetization_summary": "",
        "recommendations": [],
    }

    if not storage_state_path and not config.USER_DATA_DIR.exists():
        print("Ошибка: профиль браузера не найден. Строим анализ на локальной истории.")
        parsed = analyze_dzen_metrics("", "", history=history, archive_dir=config.ARCHIVE_DIR)
        metrics_data.update(parsed)
        return metrics_data

    with sync_playwright() as p:
        if storage_state_path:
            browser = p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
            )
            context = browser.new_context(
                storage_state=str(storage_state_path),
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
            )
        else:
            context = p.chromium.launch_persistent_context(
                user_data_dir=str(config.USER_DATA_DIR),
                headless=True,
                args=["--no-sandbox"],
            )
        page = context.new_page()

        try:
            print("1. Переход в статистику публикаций...")
            stats_url = f"{BASE_STUDIO_URL}/publications-stat"
            try:
                page.goto(stats_url, wait_until="domcontentloaded", timeout=35000)
            except Exception as e_stat:
                print(f"⚠️ Предупреждение: первичная загрузка статистики: {e_stat}. Повтор...")
                time.sleep(3)
                page.goto(stats_url, wait_until="domcontentloaded", timeout=35000)
            time.sleep(3)

            stats_screenshot = config.BASE_DIR / "analytics_stats.png"
            page.screenshot(path=str(stats_screenshot))

            stats_text = page.locator("body").inner_text()
            metrics_data["statistics_summary"] = stats_text[:1500]

            print("2. Переход в раздел Монетизация...")
            money_url = f"{BASE_STUDIO_URL}/money"
            try:
                page.goto(money_url, wait_until="domcontentloaded", timeout=35000)
            except Exception as e_mon:
                print(f"⚠️ Предупреждение: первичная загрузка монетизации: {e_mon}. Повтор...")
                time.sleep(3)
                page.goto(money_url, wait_until="domcontentloaded", timeout=35000)
            time.sleep(3)

            money_screenshot = config.BASE_DIR / "analytics_monetization.png"
            page.screenshot(path=str(money_screenshot))

            money_text = page.locator("body").inner_text()
            metrics_data["monetization_summary"] = money_text[:1500]

            parsed = analyze_dzen_metrics(
                stats_text,
                money_text,
                history=history,
                archive_dir=config.ARCHIVE_DIR,
            )
            metrics_data.update(parsed)

            history.append(metrics_data)
            with open(analytics_log_file, "w", encoding="utf-8") as f:
                json.dump(history, f, indent=2, ensure_ascii=False)

            print("АНАЛИЗ КАНАЛА ЗАВЕРШЕН УСПЕШНО!")

            if storage_state_path and storage_state_path.exists():
                try:
                    storage_state_path.unlink()
                except Exception:
                    pass

            context.close()
            return metrics_data

        except Exception as err:
            print(f"Ошибка сбора аналитики: {err}")
            parsed = analyze_dzen_metrics(
                metrics_data.get("statistics_summary", ""),
                metrics_data.get("monetization_summary", ""),
                history=history,
                archive_dir=config.ARCHIVE_DIR,
            )
            metrics_data.update(parsed)
            context.close()
            return metrics_data


if __name__ == "__main__":
    collect_analytics()
