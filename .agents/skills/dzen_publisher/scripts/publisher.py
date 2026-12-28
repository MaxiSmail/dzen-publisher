import base64
import json
import os
import random
import re
import time
from pathlib import Path
from typing import Optional

from playwright.sync_api import TimeoutError, sync_playwright

import config
import telegram_notifier
from neuro_core.editorial import parse_dzen_blocks
from neuro_core.validator import sanitize_dzen_markdown_links

LAST_PUBLISHED_URL: str = ""


def _extract_published_article_url(page, title: str = "") -> str:
    """Извлекает точную ссылку опубликованной статьи Дзена (/a/...) после публикации."""
    fallback = f"https://dzen.ru/{getattr(config, 'CHANNEL_SLUG', 'neuro_hacks_ai')}"
    try:
        cur_url = str(getattr(page, "url", "") or "")
        if "dzen.ru/a/" in cur_url:
            return cur_url.split("?")[0]

        # Проверяем ссылки на самой странице студии/публикаций
        hrefs = page.evaluate(
            """() => Array.from(document.querySelectorAll('a[href]')).map(a => ({
                href: a.href || '',
                text: (a.innerText || '').trim()
            }))"""
        )
        if isinstance(hrefs, list):
            title_low = (title or "").strip().lower()[:30]
            for item in hrefs:
                href = str(item.get("href") or "")
                txt = str(item.get("text") or "").lower()
                if "dzen.ru/a/" in href and title_low and title_low in txt:
                    return href.split("?")[0]
            for item in hrefs:
                href = str(item.get("href") or "")
                if "dzen.ru/a/" in href:
                    return href.split("?")[0]
    except Exception:
        pass
    return fallback


def type_humanlike(page, text: str):
    """
    Симулирует естественную печать живого человека:
    вводит слова с плавающими задержками клавиш (10-35 мс) и делает паузы на знаках препинания.
    """
    words = text.split(" ")
    for idx, word in enumerate(words):
        token = word + (" " if idx < len(words) - 1 else "")
        page.keyboard.type(token, delay=random.randint(10, 35))

        if word.endswith((",", ".", "!", "?", ";", ":")):
            time.sleep(random.uniform(0.2, 0.6))
        elif random.random() < 0.12:
            time.sleep(random.uniform(0.15, 0.45))


def _upload_dzen_image(page, image_file: Path, label: str = "изображение") -> bool:
    """Загружает изображение в редактор Дзена через нативный боковой загрузчик на пустой строке."""
    if not image_file or not Path(image_file).exists():
        return False
    print(f"Загрузка {label} в Дзен: {image_file}...")
    try:
        side_btn = page.locator('[class*="side-button__sideButton"]').first
        if not side_btn.is_visible(timeout=2500):
            # Боковая кнопка '+' в Дзене появляется именно на новой пустой строке
            page.keyboard.press("Enter")
            time.sleep(0.8)
        if side_btn.is_visible(timeout=5000):
            side_btn.scroll_into_view_if_needed()
            side_btn.click()
            time.sleep(1.0)
            file_btn = page.locator('[class*="image-popup__fileButton"], input[type="file"]').first
            if file_btn.evaluate("el => el.tagName === 'INPUT'") is True:
                file_btn.set_input_files(str(Path(image_file).resolve()))
            else:
                with page.expect_file_chooser(timeout=8000) as fc_info:
                    file_btn.click()
                fc = fc_info.value
                fc.set_files(str(Path(image_file).resolve()))
            print(f"{label.capitalize()} передано в загрузчик Дзена. Ожидание завершения отгрузки...")
            time.sleep(5.0)
            page.keyboard.press("Enter")
            time.sleep(1.0)
            return True
    except Exception as img_err:
        print(f"Предупреждение: Ошибка вставки {label}: {img_err}")
    return False


def prepare_dzen_render_blocks(raw_content: str) -> list[dict]:
    """
    Разбирает текст статьи Дзена на структурированные блоки (heading, prompt, visual, paragraph),
    очищая Markdown-ссылки, маркеры `## `, `[PROMPT]`/`[/PROMPT]` и извлекая `[[VISUAL_N]]` даже внутри абзацев.
    """
    cleaned = sanitize_dzen_markdown_links(raw_content or "")
    blocks = parse_dzen_blocks(cleaned)
    normalized: list[dict] = []

    for blk in blocks:
        btype = blk.get("type")
        if btype == "visual":
            normalized.append(blk)
            continue

        raw_text = str(blk.get("text") or "").strip()
        raw_text = raw_text.replace("[PROMPT]", "").replace("[/PROMPT]", "").strip()
        if not raw_text:
            continue

        # Разбиваем блок по инлайн-маркерам [[VISUAL_N]], не теряя ни текст, ни визуальные вставки
        segments = re.split(r"(\[\[VISUAL_\d+\]\])", raw_text)
        for seg in segments:
            vis_match = re.fullmatch(r"\[\[VISUAL_(\d+)\]\]", seg.strip())
            if vis_match:
                normalized.append({"type": "visual", "index": int(vis_match.group(1))})
                continue

            text = re.sub(r"[ \t]{2,}", " ", seg).strip()
            if not text:
                continue

            if btype == "paragraph":
                is_legacy_heading = text.isupper() and len(text) < 80 and not text.endswith(".")
                if is_legacy_heading:
                    normalized.append({"type": "heading", "text": text})
                else:
                    normalized.append({"type": "paragraph", "text": text})
            elif btype == "heading":
                normalized.append({"type": "heading", "text": text.lstrip("#").strip()})
            else:
                normalized.append({"type": btype, "text": text})

    return normalized


def _type_article_blocks(
    page,
    article_data: dict,
    inline_images: Optional[list[Path]] = None,
) -> None:
    """Печатает разобранные блоки статьи и загружает встроенные визуалы в точках [[VISUAL_N]]."""
    blocks = prepare_dzen_render_blocks(article_data.get("content", ""))
    inline_list = [Path(p) for p in (inline_images or []) if p and Path(p).exists()]
    uploaded_indices: set[int] = set()

    print(f"Всего структурных блоков для публикации: {len(blocks)} (встроенных картинок: {len(inline_list)})")

    # Гарантируем, что каждая встроенная картинка привязана к точке вставки (текст -> картинка -> текст)
    present_visual_indices = {int(b["index"]) - 1 for b in blocks if b["type"] == "visual"}
    missing_indices = [i for i in range(len(inline_list)) if i not in present_visual_indices]
    if missing_indices and len(blocks) > 2:
        total_b = len(blocks)
        for pos_i, vis_idx in enumerate(missing_indices, start=1):
            slot = max(1, min(total_b - 1, round(total_b * pos_i / (len(missing_indices) + 1))))
            blocks.insert(slot, {"type": "visual", "index": vis_idx + 1})

    for blk in blocks:
        btype = blk["type"]
        if btype == "visual":
            vis_idx = int(blk["index"]) - 1
            if 0 <= vis_idx < len(inline_list) and vis_idx not in uploaded_indices:
                _upload_dzen_image(page, inline_list[vis_idx], label=f"визуал #{vis_idx + 1}")
                uploaded_indices.add(vis_idx)
            continue

        text = blk["text"]
        if btype == "heading":
            print(f"Печать подзаголовка H2: '{text}'...")
            page.keyboard.press("Control+B")
            time.sleep(0.2)
            type_humanlike(page, text)
            time.sleep(0.2)
            page.keyboard.press("Control+B")
        elif btype == "prompt":
            print("Печать блока готового промпта...")
            page.keyboard.press("Control+B")
            time.sleep(0.15)
            type_humanlike(page, "Готовый промпт:")
            time.sleep(0.15)
            page.keyboard.press("Control+B")
            page.keyboard.press("Enter")
            for p_line in text.splitlines():
                p_line = p_line.strip()
                if p_line:
                    type_humanlike(page, p_line)
                    page.keyboard.press("Enter")
                    time.sleep(random.uniform(0.15, 0.35))
            continue
        else:
            type_humanlike(page, text)

        page.keyboard.press("Enter")
        time.sleep(random.uniform(0.3, 0.6))


def publish_to_dzen(
    article_data: dict,
    image_path: Optional[Path] = None,
    headless: bool = True,
    inline_images: Optional[list[Path]] = None,
) -> bool:
    print("=" * 60)
    print("НАЧАЛО ПУБЛИКАЦИИ В ДЗЕН (ИИ-ДИРЕКТОР КАНАЛА)")
    print("=" * 60)

    # Поддержка гибридного режима авторизации (Локальный профиль, env или локальный github_session_secret.txt)
    session_secret_b64 = os.environ.get("DZEN_SESSION_STATE")
    if not session_secret_b64:
        local_secret_file = config.BASE_DIR / "github_session_secret.txt"
        if local_secret_file.exists():
            print("Обнаружен локальный файл сессии github_session_secret.txt (Multi-PC Fallback)!")
            session_secret_b64 = local_secret_file.read_text(encoding="utf-8").strip()

    storage_state_path = None

    if session_secret_b64:
        print("Обнаружен секрет авторизации DZEN_SESSION_STATE!")
        try:
            decoded_json = base64.b64decode(session_secret_b64.encode("utf-8")).decode("utf-8")
            storage_state_path = config.BASE_DIR / "temp_storage_state.json"
            with open(storage_state_path, "w", encoding="utf-8") as f:
                f.write(decoded_json)
        except Exception as err:
            print(f"Ошибка декодирования DZEN_SESSION_STATE: {err}")

    if not storage_state_path and not config.USER_DATA_DIR.exists():
        print("Ошибка: профиль авторизации не найден!")
        return False

    with sync_playwright() as p:
        print("Запуск браузера...")
        browser_args = [
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-dev-shm-usage",
            "--disable-blink-features=AutomationControlled",
            "--disable-features=IsolateOrigins,site-per-process",
        ]

        if storage_state_path:
            browser = p.chromium.launch(
                headless=headless,
                args=browser_args,
            )
            context = browser.new_context(
                storage_state=str(storage_state_path),
                viewport={"width": 1920, "height": 1080},
                device_scale_factor=1,
                permissions=["clipboard-read", "clipboard-write"],
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
            )
        else:
            context = p.chromium.launch_persistent_context(
                user_data_dir=str(config.USER_DATA_DIR),
                headless=headless,
                args=browser_args + ["--start-maximized"],
                no_viewport=True,
                permissions=["clipboard-read", "clipboard-write"],
            )

        page = context.pages[0] if context.pages else context.new_page()

        try:
            print("1. Открытие Студии Дзена (отказоустойчивый переход с автоповторами)...")
            channel_id = getattr(config, "CHANNEL_ID", "623c51ed88b1104ddc4eb738")
            channel_slug = getattr(config, "CHANNEL_SLUG", "neuro_hacks_ai")

            studio_candidates = [
                f"https://dzen.ru/profile/editor/{channel_slug}",
                f"https://dzen.ru/profile/editor/id/{channel_id}",
            ]

            nav_success = False
            last_err = None

            for attempt in range(1, 5):
                for candidate_url in studio_candidates:
                    try:
                        print(f"Попытка {attempt}/4 навигации: {candidate_url}...")
                        page.goto(candidate_url, wait_until="domcontentloaded", timeout=45000)
                        time.sleep(random.uniform(2.5, 4.0))
                        page.keyboard.press("Escape")
                        time.sleep(1.0)

                        current_url = page.url
                        if "passport.yandex" in current_url or "dzen.ru/auth" in current_url:
                            print(f"❌ КРИТИЧЕСКАЯ ОШИБКА: Авторизация Дзена истекла! Текущий URL: {current_url}")
                            err_screenshot = config.BASE_DIR / "error_screenshot.png"
                            page.screenshot(path=str(err_screenshot))
                            telegram_notifier.send_error_notification(
                                "Сессия Яндекс.Дзена истекла (редирект на страницу входа). Запустите login.bat для обновления профиля!",
                                screenshot_path=err_screenshot,
                            )
                            context.close()
                            return False

                        if (
                            "dzen.ru/profile/editor" in current_url
                            or "dzen.ru/media" in current_url
                            or page.locator('[class*="addButton"], button:has-text("Создать")').count() > 0
                        ):
                            print(f"✅ Успешный вход в Студию Дзена ({current_url})!")
                            nav_success = True
                            break
                    except Exception as e_nav:
                        last_err = e_nav
                        print(f"⚠️ Сбой перехода на {candidate_url}: {e_nav}")
                        time.sleep(3)

                if nav_success:
                    break

                try:
                    print("Прогрев корневого домена https://dzen.ru/...")
                    page.goto("https://dzen.ru/", wait_until="domcontentloaded", timeout=30000)
                    time.sleep(3)
                except Exception:
                    pass

                wait_retry = attempt * 10
                print(f"Ожидание {wait_retry} сек. перед повторной попыткой открытия Студии...")
                time.sleep(wait_retry)

            if not nav_success:
                raise RuntimeError(f"Не удалось подключиться к Студии Дзена после нескольких попыток: {last_err}")

            print("2. Открываем меню добавления публикации...")
            add_btn = page.locator('[class*="addButton"]').first
            add_btn.wait_for(state="visible", timeout=20000)
            add_btn.click()
            time.sleep(1.5)

            print("3. Выбираем 'Написать статью'...")
            art_btn = page.get_by_text("Написать статью").first
            try:
                art_btn.wait_for(state="visible", timeout=10000)
            except Exception:
                art_btn = page.locator('text="Написать статью"').first
                art_btn.wait_for(state="visible", timeout=10000)
            art_btn.click()

            print("4. Ожидаем загрузку редактора...")
            page.wait_for_selector('[contenteditable="true"]', timeout=30000)
            time.sleep(2.0)

            # Закрываем любые онбординг-подсказки, оверлеи и модальные окна Дзена
            for _ in range(3):
                page.keyboard.press("Escape")
                time.sleep(0.3)
            try:
                page.evaluate(
                    """() => {
                    const popups = document.querySelectorAll('.ReactModalPortal, .ReactModal__Overlay, [class*="help-popup"], [class*="modal-"], [class*="tooltip"]');
                    popups.forEach(p => p.remove());
                }"""
                )
            except Exception:
                pass
            time.sleep(1.0)

            print("5. Ввод заголовка статьи...")
            title_element = page.locator('[contenteditable="true"]').first
            title_element.click(force=True)
            time.sleep(0.5)
            type_humanlike(page, article_data["title"])
            print(f"Заголовок успешно набран: '{article_data['title']}'")
            time.sleep(1.5)

            print("6. Фокусируемся на текстовом поле...")
            body_element = page.locator('[contenteditable="true"]').nth(1)
            body_element.click(force=True)
            time.sleep(1.0)

            # Вставка обложки статьи через нативный файловый загрузчик Дзена
            if image_path and Path(image_path).exists():
                _upload_dzen_image(page, Path(image_path), label="обложка")

            # Ввод очищенного текста и встроенных визуалов ([[VISUAL_N]])
            _type_article_blocks(page, article_data, inline_images=inline_images)

            print("Набор текста статьи успешно завершен!")
            time.sleep(2.0)

            print("7. Поиск кнопки 'Опубликовать'...")
            publish_btn = page.locator('button:has-text("Опубликовать")').first
            publish_btn.wait_for(state="visible", timeout=15000)
            publish_btn.click(force=True)
            print("Нажата первая кнопка публикации...")
            time.sleep(3.0)

            if "tags" in article_data and article_data["tags"]:
                print(f"Добавление тегов: {article_data['tags']}...")
                try:
                    tags_input = page.locator('input[placeholder*="Тег"], input[placeholder*="тег"]').first
                    if tags_input.is_visible(timeout=5000):
                        tags_input.click(force=True)
                        time.sleep(0.5)
                        for tag in article_data["tags"]:
                            type_humanlike(page, tag)
                            time.sleep(0.4)
                            page.keyboard.press("Enter")
                            time.sleep(0.4)
                        print("Теги успешно добавлены.")
                except Exception as tag_err:
                    print(f"Теги пропущены: {tag_err}")

            print("8. Нажатие финальной кнопки публикации...")
            final_publish_btn = page.locator('button:has-text("Опубликовать")').last
            final_publish_btn.wait_for(state="visible", timeout=15000)
            time.sleep(1.5)
            final_publish_btn.click(force=True)
            print("Финальная кнопка публикации нажата!")

            time.sleep(6.0)
            print("Публикация успешно завершена!")

            global LAST_PUBLISHED_URL
            LAST_PUBLISHED_URL = _extract_published_article_url(page, article_data.get("title", ""))
            print(f"🔗 URL опубликованной статьи Дзена: {LAST_PUBLISHED_URL}")

            screenshot_path = config.BASE_DIR / "latest_publication.png"
            page.screenshot(path=str(screenshot_path))
            print(f"Скриншот публикации сохранен в: {screenshot_path}")

            if storage_state_path and storage_state_path.exists():
                try:
                    storage_state_path.unlink()
                except Exception:
                    pass

            context.close()
            return True

        except TimeoutError as te:
            print(f"Превышено время ожидания элементов интерфейса: {te}")
            err_screenshot = config.BASE_DIR / "error_screenshot.png"
            try:
                page.screenshot(path=str(err_screenshot))
                telegram_notifier.send_error_notification(
                    f"Таймаут элементов интерфейса Дзен: {te}",
                    screenshot_path=err_screenshot,
                )
            except Exception:
                pass
            context.close()
            return False
        except Exception as e:
            print(f"Критическая ошибка при публикации: {e}")
            err_screenshot = config.BASE_DIR / "error_screenshot.png"
            try:
                page.screenshot(path=str(err_screenshot))
                telegram_notifier.send_error_notification(
                    f"Критическая ошибка публикации: {e}",
                    screenshot_path=err_screenshot,
                )
            except Exception:
                pass
            context.close()
            return False
