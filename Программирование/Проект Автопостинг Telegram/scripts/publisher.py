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
    """Обеспечивает укладку текста поста в лимит символов без поломки HTML-тегов."""
    if len(text) <= max_chars and not check_telegram_html_budget(text, max_len=max_chars):
        return text

    cutoff = max_chars - 30
    trimmed = text[:cutoff]
    for separator in ["\n\n", ".\n", ". ", "\n"]:
        pos = trimmed.rfind(separator)
        if pos > 300:
            trimmed = trimmed[: pos + (1 if separator.startswith(".") else 0)]
            break

    soup = BeautifulSoup(trimmed, "html.parser")
    result = str(soup)
    if len(result) > max_chars:
        return soup.get_text()[:max_chars]
    return result


def build_bot_reply_markup(
    button_text: str = "📖 Полный разбор в Дзене",
    url: Optional[str] = None,
) -> dict[str, Any]:
    """Формирует inline-кнопку перехода на конкретную статью Дзена (или канал, если URL не передан)."""
    target_url = (url or "").strip() or config.DZEN_URL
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
        return config.BRAND_NAME
    if len(candidate) <= max_len:
        return candidate

    clipped = candidate[:max_len]
    if " " in clipped:
        word_boundary = clipped.rsplit(" ", 1)[0].rstrip(" .,:;—-")
        if len(word_boundary) >= 12:
            return word_boundary
    return config.BRAND_NAME


def publish_text_to_telegram(
    formatted_text: str,
    *,
    reply_markup: Optional[dict[str, Any]] = None,
    disable_web_page_preview: bool = True,
) -> bool:
    """
    Публикует развёрнутый живой текстовый разбор / шпаргалку в Telegram (sendMessage до 3800 символов)
    с поддержкой <code> и <blockquote expandable> без принудительного обрезания под лимит фото.
    """
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
        print("Ошибка: TELEGRAM_BOT_TOKEN или TELEGRAM_CHAT_ID не найдены в .env!")
        return False

    print(f"Публикация текстового разбора в Telegram-канал ({config.TELEGRAM_CHAT_ID})...")
    proxies = {"http": TELEGRAM_PROXY_URL, "https": TELEGRAM_PROXY_URL} if TELEGRAM_PROXY_URL else None
    url_msg = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
    safe_text = prepare_telegram_caption(formatted_text, max_chars=config.TEXT_MAX_LEN)

    for attempt in range(1, 4):
        try:
            payload: dict[str, Any] = {
                "chat_id": config.TELEGRAM_CHAT_ID,
                "text": safe_text,
                "parse_mode": "HTML",
                "disable_web_page_preview": disable_web_page_preview,
            }
            if reply_markup:
                payload["reply_markup"] = reply_markup

            res = requests.post(url_msg, json=payload, timeout=30, proxies=proxies)
            if res.status_code == 200:
                print("✅ Текстовый разбор/шпаргалка успешно опубликован в Telegram!")
                send_admin_notification(safe_text, success=True)
                return True

            print(f"⚠️ Ошибка sendMessage с HTML ({res.status_code}): {res.text[:250]}. Пробуем чистый текст...")
            clean_text = BeautifulSoup(safe_text, "html.parser").get_text()[: config.TEXT_MAX_LEN]
            fb_payload: dict[str, Any] = {
                "chat_id": config.TELEGRAM_CHAT_ID,
                "text": clean_text,
                "disable_web_page_preview": disable_web_page_preview,
            }
            if reply_markup:
                fb_payload["reply_markup"] = reply_markup
            res2 = requests.post(url_msg, json=fb_payload, timeout=30, proxies=proxies)
            if res2.status_code == 200:
                print("✅ Текстовый пост опубликован в Telegram (чистый текст)!")
                send_admin_notification(clean_text, success=True)
                return True
        except Exception as exc:
            print(f"Попытка sendMessage {attempt}/3 завершилась ошибкой: {exc}")
            if attempt < 3:
                time.sleep(4)

    send_admin_notification(formatted_text, success=False)
    return False


def publish_to_telegram(
    formatted_text: str,
    image_path: Optional[Path],
    image_url: Optional[str] = None,
    *,
    reply_markup: Optional[dict[str, Any]] = None,
) -> bool:
    """
    Публикует короткий визуальный пост в Telegram единым sendPhoto (фото + подпись <= 1024 символов).
    """
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
        print("Ошибка: TELEGRAM_BOT_TOKEN или TELEGRAM_CHAT_ID не найдены в .env!")
        return False

    print(f"Публикация поста с иллюстрацией в Telegram-канал ({config.TELEGRAM_CHAT_ID})...")
    proxies = {"http": TELEGRAM_PROXY_URL, "https": TELEGRAM_PROXY_URL} if TELEGRAM_PROXY_URL else None

    resolved_image = Path(image_path) if image_path else None
    if not resolved_image or not resolved_image.exists() or resolved_image.stat().st_size <= 1000:
        print("ℹ️ Изображение отсутствует — генерируем журнальную карточку для sendPhoto...")
        plain_title = _extract_card_headline(formatted_text, max_len=64)
        resolved_image, _ = image_gen.generate_branded_card(plain_title)

    url_photo = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendPhoto"
    caption = prepare_telegram_caption(formatted_text, max_chars=config.CAPTION_MAX_LEN)

    for attempt in range(1, 4):
        try:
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
                print("✅ Пост с иллюстрацией успешно опубликован в Telegram (sendPhoto)!")
                send_admin_notification(caption, success=True)
                return True

            print(f"⚠️ Ошибка sendPhoto с HTML ({res.status_code}: {res.text}). Повторяем с чистым текстом...")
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
                print("✅ Пост опубликован в Telegram (sendPhoto, чистый текст)!")
                send_admin_notification(clean_caption, success=True)
                return True

            print(f"Ошибка отправки sendPhoto: {res.status_code} - {res.text}")
        except Exception as e:
            print(f"Попытка {attempt} завершилась ошибкой: {e}")
            if attempt < 3:
                time.sleep(5)

    send_admin_notification(formatted_text, success=False)
    return False


def publish_document_to_telegram(
    doc_path: Path,
    caption: str,
    *,
    reply_markup: Optional[dict[str, Any]] = None,
) -> bool:
    """Публикует красиво свёрстанную PDF-шпаргалку прямо в Telegram-канал."""
    target = Path(doc_path)
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID or not target.is_file():
        print(f"Ошибка sendDocument: не заданы токен/канал или файл не найден ({target}).")
        return False

    print(f"Публикация PDF-шпаргалки в Telegram-канал ({config.TELEGRAM_CHAT_ID}): {target.name}...")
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
                    files={"document": (target.name, f, "application/pdf")},
                    timeout=45,
                    proxies=proxies,
                )
            if res.status_code == 200:
                print(f"✅ PDF-шпаргалка {target.name} успешно опубликована в Telegram!")
                send_admin_notification(f"📄 PDF-шпаргалка: {target.name}\n\n{safe_caption}", success=True)
                return True
            print(f"⚠️ Ошибка sendDocument ({res.status_code}): {res.text[:250]}")
        except Exception as exc:
            print(f"Попытка sendDocument {attempt}/3 завершилась ошибкой: {exc}")
        if attempt < 3:
            time.sleep(4)
    send_admin_notification(f"📄 PDF-шпаргалка: {target.name}", success=False)
    return False


def send_admin_notification(post_text: str, success: bool = True, *, custom_header: str = ""):
    """Отправляет уведомление администратору в ЛС о публикации или срабатывании стоп-крана."""
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_ADMIN_CHAT_ID:
        return

    status_icon = "✅" if success else "🛑"
    header = custom_header or (
        f"{status_icon} Отчет Telegram ({config.BRAND_NAME}): "
        + ("Успешно опубликовано" if success else "Публикация остановлена / ошибка")
    )

    admin_msg = f"<b>{header}</b>\n\n{post_text[:650]}"
    url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
    proxies = {"http": TELEGRAM_PROXY_URL, "https": TELEGRAM_PROXY_URL} if TELEGRAM_PROXY_URL else None

    try:
        requests.post(
            url,
            json={"chat_id": config.TELEGRAM_ADMIN_CHAT_ID, "text": admin_msg, "parse_mode": "HTML"},
            timeout=15,
            proxies=proxies,
        )
    except Exception as e:
        print(f"Ошибка отправки уведомления админу: {e}")
