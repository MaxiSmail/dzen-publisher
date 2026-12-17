import json
import os
import time
from pathlib import Path
from typing import Any, Optional

import requests
from bs4 import BeautifulSoup

import config
import image_gen
from neuro_core.validator import check_telegram_html_budget

TELEGRAM_PROXY_URL = os.getenv("TELEGRAM_PROXY_URL")


def prepare_telegram_caption(text: str, max_chars: int = 1024) -> str:
    """Обеспечивает, чтобы текст поста укладывался в лимит caption (1024 символа) без поломки HTML-тегов."""
    if len(text) <= max_chars and not check_telegram_html_budget(text, max_len=max_chars):
        return text

    # Ищем конец последнего абзаца или предложения перед лимитом
    cutoff = max_chars - 30
    trimmed = text[:cutoff]
    for separator in ["\n\n", ".\n", ". ", "\n"]:
        pos = trimmed.rfind(separator)
        if pos > 300:
            trimmed = trimmed[: pos + (1 if separator.startswith(".") else 0)]
            break

    # Закрываем незакрытые теги с помощью BeautifulSoup
    soup = BeautifulSoup(trimmed, "html.parser")
    result = str(soup)
    if len(result) > max_chars:
        return soup.get_text()[:max_chars]
    return result


def build_bot_reply_markup(
    button_text: str = "📖 Подробные статьи в Дзене",
    url: Optional[str] = None,
) -> dict[str, Any]:
    """Формирует inline-кнопку перехода на канал Дзен (без ссылок на ботов)."""
    target_url = url or config.DZEN_URL
    return {
        "inline_keyboard": [
            [{"text": button_text, "url": target_url}],
        ]
    }


def _extract_card_headline(formatted_text: str, max_len: int = 64) -> str:
    """Извлекает аккуратный заголовок для карточки без обрыва слов посередине."""
    soup = BeautifulSoup(formatted_text or "", "html.parser")
    bold_tag = soup.find(["b", "strong"])
    candidate = bold_tag.get_text(" ", strip=True) if bold_tag else ""
    if not candidate:
        raw_lines = [ln.strip() for ln in soup.get_text("\n").splitlines() if ln.strip()]
        candidate = raw_lines[0] if raw_lines else ""

    candidate = " ".join(candidate.split()).strip(" .,:;—-")
    if not candidate:
        return "НейроСети 2026"
    if len(candidate) <= max_len:
        return candidate

    # Пробуем закончить на границе предложения или слова без обрыва
    clipped = candidate[:max_len]
    if " " in clipped:
        word_boundary = clipped.rsplit(" ", 1)[0].rstrip(" .,:;—-")
        if len(word_boundary) >= 12:
            return word_boundary
    return "НейроСети 2026"


def publish_to_telegram(
    formatted_text: str,
    image_path: Optional[Path],
    image_url: Optional[str] = None,
    *,
    reply_markup: Optional[dict[str, Any]] = None,
) -> bool:
    """
    Публикует пост в Telegram СТРОГО единым сообщением sendPhoto (фото + подпись <= 1024 символов).
    Никогда не разделяет пост на два сообщения и не откатывается к sendMessage без изображения.
    """
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
        print("Ошибка: TELEGRAM_BOT_TOKEN или TELEGRAM_CHAT_ID не найдены в .env!")
        return False

    print(f"Публикация поста в Telegram-канал ({config.TELEGRAM_CHAT_ID})...")

    proxies = None
    if TELEGRAM_PROXY_URL:
        proxies = {
            "http": TELEGRAM_PROXY_URL,
            "https": TELEGRAM_PROXY_URL,
        }
        print(f"Используется прокси для Telegram: {TELEGRAM_PROXY_URL}")

    # Гарантируем наличие валидного изображения (если файл отсутствует — рендерим локальную HTML-карточку)
    resolved_image = Path(image_path) if image_path else None
    if not resolved_image or not resolved_image.exists() or resolved_image.stat().st_size <= 1000:
        print("ℹ️ Изображение отсутствует — генерируем локальную брендированную карточку для единого sendPhoto...")
        plain_title = _extract_card_headline(formatted_text, max_len=64)
        resolved_image, _ = image_gen.generate_branded_card(plain_title)

    url_photo = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendPhoto"
    caption = prepare_telegram_caption(formatted_text, max_chars=config.CAPTION_MAX_LEN)

    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        try:
            print(f"Попытка отправки sendPhoto {attempt}/{max_attempts}...")
            payload: dict[str, Any] = {
                "chat_id": config.TELEGRAM_CHAT_ID,
                "caption": caption,
                "parse_mode": "HTML",
            }
            if reply_markup:
                payload["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)

            with open(resolved_image, "rb") as photo_file:
                res = requests.post(
                    url_photo,
                    data=payload,
                    files={"photo": photo_file},
                    timeout=35,
                    proxies=proxies,
                )

            if res.status_code == 200:
                print("✅ Пост с обложкой успешно опубликован в Telegram (единое sendPhoto)!")
                send_admin_notification(caption, success=True)
                return True

            # Если ошибка 400 из-за HTML-тегов, повторяем sendPhoto с чистым текстом подписи (без sendMessage!)
            print(f"⚠️ Ошибка sendPhoto с HTML ({res.status_code}: {res.text}). Повторяем sendPhoto с чистым текстом...")
            clean_caption = BeautifulSoup(caption, "html.parser").get_text()[: config.CAPTION_MAX_LEN]
            fallback_payload: dict[str, Any] = {
                "chat_id": config.TELEGRAM_CHAT_ID,
                "caption": clean_caption,
            }
            if reply_markup:
                fallback_payload["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)

            with open(resolved_image, "rb") as photo_file:
                res = requests.post(
                    url_photo,
                    data=fallback_payload,
                    files={"photo": photo_file},
                    timeout=35,
                    proxies=proxies,
                )

            if res.status_code == 200:
                print("✅ Пост с обложкой успешно опубликован в Telegram (sendPhoto с чистым текстом)!")
                send_admin_notification(clean_caption, success=True)
                return True

            print(f"Ошибка отправки sendPhoto: {res.status_code} - {res.text}")

        except Exception as e:
            print(f"Попытка {attempt} завершилась ошибкой: {e}")
            if attempt < max_attempts:
                time.sleep(5)

    send_admin_notification(formatted_text, success=False)
    return False


def publish_document_to_telegram(
    doc_path: Path,
    caption: str,
    *,
    reply_markup: Optional[dict[str, Any]] = None,
) -> bool:
    """Публикует полезный файл-шпаргалку / документ (Markdown, PDF, TXT) прямо в Telegram-канал."""
    target = Path(doc_path)
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID or not target.is_file():
        print(f"Ошибка sendDocument: не заданы токен/канал или файл не найден ({target}).")
        return False

    print(f"Публикация документа в Telegram-канал ({config.TELEGRAM_CHAT_ID}): {target.name}...")
    proxies = {"http": TELEGRAM_PROXY_URL, "https": TELEGRAM_PROXY_URL} if TELEGRAM_PROXY_URL else None
    url_doc = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendDocument"
    safe_caption = prepare_telegram_caption(caption, max_chars=config.CAPTION_MAX_LEN)

    for attempt in range(1, 4):
        try:
            payload: dict[str, Any] = {
                "chat_id": config.TELEGRAM_CHAT_ID,
                "caption": safe_caption,
                "parse_mode": "HTML",
            }
            if reply_markup:
                payload["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
            with open(target, "rb") as f:
                res = requests.post(
                    url_doc,
                    data=payload,
                    files={"document": (target.name, f)},
                    timeout=45,
                    proxies=proxies,
                )
            if res.status_code == 200:
                print(f"✅ Документ {target.name} успешно опубликован в Telegram-канал ({config.TELEGRAM_CHAT_ID})!")
                send_admin_notification(f"📎 Документ: {target.name}\n\n{safe_caption}", success=True)
                return True
            print(f"⚠️ Ошибка sendDocument ({res.status_code}): {res.text[:250]}")
        except Exception as exc:
            print(f"Попытка sendDocument {attempt}/3 завершилась ошибкой: {exc}")
        if attempt < 3:
            time.sleep(4)
    send_admin_notification(f"📎 Документ: {target.name}", success=False)
    return False


def publish_video_to_telegram(
    video_path: Path,
    caption: str,
    *,
    reply_markup: Optional[dict[str, Any]] = None,
    width: int = 1080,
    height: int = 1920,
) -> bool:
    """Публикует вертикальный 9:16 видеоролик (MP4) прямо в Telegram-канал через sendVideo."""
    target = Path(video_path)
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID or not target.is_file():
        print(f"Ошибка sendVideo: не заданы токен/канал или видео не найдено ({target}).")
        return False

    print(f"Публикация видео в Telegram-канал ({config.TELEGRAM_CHAT_ID}): {target.name}...")
    proxies = {"http": TELEGRAM_PROXY_URL, "https": TELEGRAM_PROXY_URL} if TELEGRAM_PROXY_URL else None
    url_vid = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendVideo"
    safe_caption = prepare_telegram_caption(caption, max_chars=config.CAPTION_MAX_LEN)

    for attempt in range(1, 4):
        try:
            payload: dict[str, Any] = {
                "chat_id": config.TELEGRAM_CHAT_ID,
                "caption": safe_caption,
                "parse_mode": "HTML",
                "supports_streaming": "true",
                "width": width,
                "height": height,
            }
            if reply_markup:
                payload["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
            with open(target, "rb") as f:
                res = requests.post(
                    url_vid,
                    data=payload,
                    files={"video": (target.name, f, "video/mp4")},
                    timeout=120,
                    proxies=proxies,
                )
            if res.status_code == 200:
                print(f"✅ Видеоролик {target.name} успешно опубликован в Telegram-канал ({config.TELEGRAM_CHAT_ID})!")
                send_admin_notification(f"🎬 Видео: {target.name}\n\n{safe_caption}", success=True)
                return True
            print(f"⚠️ Ошибка sendVideo ({res.status_code}): {res.text[:250]}")
        except Exception as exc:
            print(f"Попытка sendVideo {attempt}/3 завершилась ошибкой: {exc}")
        if attempt < 3:
            time.sleep(5)
    send_admin_notification(f"🎬 Видео: {target.name}", success=False)
    return False


def send_admin_notification(post_text: str, success: bool = True):
    """Отправляет уведомление администратору в ЛС об успешном или неудачном выходе поста."""
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_ADMIN_CHAT_ID:
        return

    status_icon = "✅" if success else "❌"
    status_text = "Успешно опубликован в канал" if success else "Ошибка публикации в канал"

    admin_msg = (
        f"<b>{status_icon} Отчет автопостинга: {status_text}</b>\n\n"
        f"<b>Текст публикации:</b>\n"
        f"{post_text[:500]}..."
    )

    url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
    proxies = {"http": TELEGRAM_PROXY_URL, "https": TELEGRAM_PROXY_URL} if TELEGRAM_PROXY_URL else None

    try:
        requests.post(
            url,
            json={"chat_id": config.TELEGRAM_ADMIN_CHAT_ID, "text": admin_msg, "parse_mode": "HTML"},
            timeout=15,
            proxies=proxies,
        )
        print("Уведомление администратору отправлено!")
    except Exception as e:
        print(f"Ошибка отправки уведомления админу: {e}")


if __name__ == "__main__":
    test_text = "🤖 <b>Тестовый пост автопостинга</b>\n\nВсё работает отлично!"
