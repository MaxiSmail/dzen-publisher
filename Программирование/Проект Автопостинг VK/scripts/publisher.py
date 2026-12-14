import json
import os
import time
from pathlib import Path
from typing import Any, Optional, Sequence

import requests

import config


def send_vk_admin_alert(message: str) -> bool:
    """Отправляет экстренное уведомление администратору в Telegram при сбоях VK API (Error 27/5)."""
    bot_token = config.TELEGRAM_BOT_TOKEN or os.getenv("TELEGRAM_BOT_TOKEN")
    admin_chat_id = (
        config.TELEGRAM_ADMIN_CHAT_ID
        or os.getenv("TELEGRAM_ADMIN_CHAT_ID")
        or config.TELEGRAM_CHAT_ID
        or os.getenv("TELEGRAM_CHAT_ID")
    )
    if not bot_token or not admin_chat_id:
        print(f"ℹ️ Telegram-алерт не отправлен (не заданы TELEGRAM_BOT_TOKEN / ADMIN_CHAT_ID): {message}")
        return False

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    try:
        res = requests.post(
            url,
            json={"chat_id": admin_chat_id, "text": f"⚠️ [VK Автопостинг]\n{message}", "parse_mode": "HTML"},
            timeout=15,
        )
        return res.status_code == 200
    except Exception as exc:
        print(f"⚠️ Не удалось отправить Telegram-алерт: {exc}")
        return False


def _handle_vk_api_error(method: str, error_obj: dict[str, Any], *, using_user_token: bool) -> None:
    """Диагностирует типовые ошибки авторизации VK API (особенно Error 27 и Error 5)."""
    code = error_obj.get("error_code")
    msg = error_obj.get("error_msg", "Неизвестная ошибка VK API")
    if code == 27:
        if not config.VK_USER_TOKEN:
            diag = (
                f"VK Error 27 в методе {method}: {msg}. "
                "Причина: VK_USER_TOKEN не задан, используется групповой VK_ACCESS_TOKEN. "
                "Задайте пользовательский VK_USER_TOKEN со scope=photos,wall,offline,groups,video."
            )
        else:
            diag = (
                f"VK Error 27 в методе {method}: {msg}. "
                f"Токен (user={using_user_token}) не имеет прав на метод — перевыпустите VK_USER_TOKEN со scope=photos,wall,offline,groups,video."
            )
        print(f"❌ {diag}")
        send_vk_admin_alert(diag)
    elif code == 5:
        diag = (
            f"VK Error 5 (авторизация истекла/невалидна) в {method}: {msg}. "
            "Обновите VK_USER_TOKEN / VK_ACCESS_TOKEN в .env и GitHub Secrets."
        )
        print(f"❌ {diag}")
        send_vk_admin_alert(diag)
    else:
        print(f"⚠️ Ошибка VK API ({method}, код {code}): {msg}")


def create_vk_poll(
    question: str,
    options: list,
    group_id_int: int,
    token: str,
    *,
    fallback_user_token: Optional[str] = None,
) -> Optional[str]:
    """Создание интерактивного опроса ВКонтакте через polls.create API."""
    if not question or not options:
        return None
    tokens_to_try = [t for t in [token, fallback_user_token] if t]
    seen: set[str] = set()
    ordered_tokens = [t for t in tokens_to_try if not (t in seen or seen.add(t))]

    for tok in ordered_tokens:
        try:
            url = "https://api.vk.com/method/polls.create"
            params = {
                "owner_id": -group_id_int,
                "question": question[:80],
                "add_answers": json.dumps(options[:4], ensure_ascii=False),
                "access_token": tok,
                "v": "5.131",
            }
            res = requests.post(url, data=params, timeout=15)
            res.raise_for_status()
            data = res.json()
            if "response" in data:
                poll_info = data["response"]
                attachment_str = f"poll{poll_info['owner_id']}_{poll_info['id']}"
                print(f"Опрос успешно создан в ВК: {attachment_str}")
                return attachment_str
            if "error" in data:
                err = data["error"]
                if err.get("error_code") == 27 and tok != ordered_tokens[-1]:
                    print("ℹ️ polls.create вернул Error 27 для группового токена, пробуем VK_USER_TOKEN...")
                    continue
                _handle_vk_api_error("polls.create", err, using_user_token=(tok == config.VK_USER_TOKEN))
                return None
        except Exception as e:
            print(f"⚠️ Исключение при создании опроса в ВК: {e}")
    return None


def _convert_to_jpeg_fallback(image_file: Path) -> Optional[Path]:
    """Конвертирует изображение в RGB JPEG для повторной загрузки при сбое шарда pu.vk.com."""
    try:
        from PIL import Image

        jpg_path = image_file.with_name(f"{image_file.stem}_vk_retry.jpg")
        with Image.open(image_file) as im:
            im.convert("RGB").save(jpg_path, format="JPEG", quality=92)
        return jpg_path
    except Exception as conv_err:
        print(f"⚠️ Не удалось конвертировать {image_file.name} в JPEG ({conv_err}); используем исходный файл.")
        return None


def _upload_single_wall_photo(image_file: Path, group_id_int: int, upload_token: str) -> Optional[str]:
    """
    Загружает одно изображение на стену группы VK (до 4 попыток со свежим upload_url и JPEG-фоллбэком)
    и возвращает строку вложения photoX_Y.
    """
    using_user = bool(config.VK_USER_TOKEN and upload_token == config.VK_USER_TOKEN)
    upload_server_url = "https://api.vk.com/method/photos.getWallUploadServer"
    save_photo_url = "https://api.vk.com/method/photos.saveWallPhoto"
    params = {
        "group_id": group_id_int,
        "access_token": upload_token,
        "v": "5.131",
    }

    temp_jpg: Optional[Path] = None
    max_attempts = 4
    try:
        for attempt in range(1, max_attempts + 1):
            try:
                res = requests.get(upload_server_url, params=params, timeout=20)
                res.raise_for_status()
                server_data = res.json()
            except Exception as srv_err:
                print(f"⚠️ Попытка {attempt}/{max_attempts}: ошибка photos.getWallUploadServer ({srv_err})")
                if attempt < max_attempts:
                    time.sleep(1.5)
                    continue
                return None

            if not isinstance(server_data, dict):
                print(
                    f"⚠️ Попытка {attempt}/{max_attempts}: невалидный тип ответа photos.getWallUploadServer "
                    f"({type(server_data).__name__}), повторяем..."
                )
                if attempt < max_attempts:
                    time.sleep(1.5)
                    continue
                return None

            if "error" in server_data and isinstance(server_data["error"], dict):
                err_code = server_data["error"].get("error_code")
                _handle_vk_api_error("photos.getWallUploadServer", server_data["error"], using_user_token=using_user)
                if err_code in (27, 5):
                    return None
                if attempt < max_attempts:
                    time.sleep(1.5)
                    continue
                return None

            resp_data = server_data.get("response")
            if not isinstance(resp_data, dict) or not resp_data.get("upload_url"):
                print(
                    f"⚠️ Попытка {attempt}/{max_attempts}: в ответе photos.getWallUploadServer отсутствует upload_url, "
                    "повторяем..."
                )
                if attempt < max_attempts:
                    time.sleep(1.5)
                    continue
                return None

            upload_url = resp_data["upload_url"]
            upload_path = image_file
            # VK wall photo upload shards are noticeably more reliable with RGB JPEG than heavy RGBA PNGs
            if image_file.suffix.lower() not in (".jpg", ".jpeg"):
                if temp_jpg is None:
                    temp_jpg = _convert_to_jpeg_fallback(image_file)
                if temp_jpg and temp_jpg.exists():
                    upload_path = temp_jpg

            ext = upload_path.suffix.lower() or ".jpg"
            mime = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png"
            field_filename = f"slide{ext}"

            try:
                with open(upload_path, "rb") as f:
                    upload_res = requests.post(
                        upload_url,
                        files={"photo": (field_filename, f, mime)},
                        timeout=30,
                    )
            except Exception as up_exc:
                print(f"⚠️ Попытка {attempt}/{max_attempts}: ошибка отправки на pu.vk.com ({up_exc})")
                if attempt < max_attempts:
                    time.sleep(1.5)
                    continue
                return None

            if upload_res.status_code != 200:
                print(
                    f"⚠️ Попытка {attempt}/{max_attempts}: шард VK вернул HTTP {upload_res.status_code}, "
                    "запрашиваем свежий upload_url..."
                )
                if attempt < max_attempts:
                    time.sleep(1.5)
                    continue
                return None

            try:
                upload_data = upload_res.json()
            except Exception as json_err:
                print(f"⚠️ Попытка {attempt}/{max_attempts}: невалидный JSON от шарда VK ({json_err})")
                if attempt < max_attempts:
                    time.sleep(1.5)
                    continue
                return None

            if not isinstance(upload_data, dict):
                print(
                    f"⚠️ Попытка {attempt}/{max_attempts}: шард VK вернул не-dict JSON "
                    f"({type(upload_data).__name__}), повторяем со свежим upload_url..."
                )
                if attempt < max_attempts:
                    time.sleep(1.5)
                    continue
                return None

            photo_payload = upload_data.get("photo")
            server_id = upload_data.get("server")
            upload_hash = upload_data.get("hash")
            if not photo_payload or photo_payload in ("", "[]") or server_id is None or not upload_hash:
                print(
                    f"⚠️ Попытка {attempt}/{max_attempts}: шард VK вернул неполные данные "
                    f"(photo={photo_payload!r}, server={server_id!r}, has_hash={bool(upload_hash)}), "
                    "повторяем со свежим upload_url..."
                )
                if attempt < max_attempts:
                    time.sleep(1.5)
                    continue
                return None

            save_params = {
                "group_id": group_id_int,
                "server": server_id,
                "photo": photo_payload,
                "hash": upload_hash,
                "access_token": upload_token,
                "v": "5.131",
            }
            try:
                save_res = requests.post(save_photo_url, data=save_params, timeout=20)
                save_res.raise_for_status()
                save_data = save_res.json()
            except Exception as save_err:
                print(f"⚠️ Попытка {attempt}/{max_attempts}: ошибка photos.saveWallPhoto ({save_err})")
                if attempt < max_attempts:
                    time.sleep(1.5)
                    continue
                return None

            if not isinstance(save_data, dict):
                print(
                    f"⚠️ Попытка {attempt}/{max_attempts}: невалидный тип ответа photos.saveWallPhoto "
                    f"({type(save_data).__name__}), повторяем..."
                )
                if attempt < max_attempts:
                    time.sleep(1.5)
                    continue
                return None

            save_resp = save_data.get("response")
            if isinstance(save_resp, list) and len(save_resp) > 0 and isinstance(save_resp[0], dict):
                photo_info = save_resp[0]
                return f"photo{photo_info['owner_id']}_{photo_info['id']}"
            if "error" in save_data and isinstance(save_data["error"], dict):
                err_code = save_data["error"].get("error_code")
                _handle_vk_api_error("photos.saveWallPhoto", save_data["error"], using_user_token=using_user)
                if err_code in (27, 5):
                    return None
                if attempt < max_attempts:
                    time.sleep(1.5)
                    continue
                return None

            print(
                f"⚠️ Попытка {attempt}/{max_attempts}: photos.saveWallPhoto вернул пустой ответ "
                f"({save_data!r}), повторяем со свежим upload_url..."
            )
            if attempt < max_attempts:
                time.sleep(1.5)
                continue
            return None
        return None
    finally:
        if temp_jpg and temp_jpg.exists():
            try:
                temp_jpg.unlink()
            except Exception:
                pass


def upload_vk_video(
    video_path: Path,
    title: str,
    description: str = "",
    *,
    group_id_int: Optional[int] = None,
    upload_token: Optional[str] = None,
) -> Optional[str]:
    """Загружает вертикальный видеоролик 9:16 в VK (video.save) и возвращает вложение videoX_Y."""
    tok = upload_token or config.VK_USER_TOKEN or config.VK_ACCESS_TOKEN
    gid = group_id_int if group_id_int is not None else abs(int(config.VK_GROUP_ID))
    if not tok or not video_path or not Path(video_path).exists():
        return None

    using_user = bool(config.VK_USER_TOKEN and tok == config.VK_USER_TOKEN)
    try:
        res = requests.post(
            "https://api.vk.com/method/video.save",
            data={
                "group_id": gid,
                "name": title[:128],
                "description": description[:2000],
                "wallpost": 0,
                "access_token": tok,
                "v": "5.131",
            },
            timeout=25,
        )
        res.raise_for_status()
        data = res.json()
        if "error" in data:
            _handle_vk_api_error("video.save", data["error"], using_user_token=using_user)
            return None

        resp = data.get("response") or {}
        upload_url = resp.get("upload_url")
        owner_id = resp.get("owner_id", -gid)
        video_id = resp.get("video_id")
        if not upload_url or not video_id:
            return None

        with open(video_path, "rb") as vf:
            up_res = requests.post(upload_url, files={"video_file": vf}, timeout=120)
        up_res.raise_for_status()
        attachment = f"video{owner_id}_{video_id}"
        print(f"✅ Видеоролик загружен в VK: {attachment}")
        return attachment
    except Exception as exc:
        print(f"⚠️ Ошибка загрузки видео в VK: {exc}")
        return None


def publish_to_vk(
    formatted_text: str,
    image_path: Path | Sequence[Path] | None = None,
    poll_question: Optional[str] = None,
    poll_options: Optional[list] = None,
    *,
    image_paths: Optional[Sequence[Path]] = None,
    video_path: Optional[Path] = None,
    video_title: str = "",
) -> bool:
    post_token = config.VK_ACCESS_TOKEN
    upload_token = config.VK_USER_TOKEN or config.VK_ACCESS_TOKEN
    group_id = config.VK_GROUP_ID

    if not post_token or not group_id:
        print("Ошибка: VK_ACCESS_TOKEN или VK_GROUP_ID не заданы в .env!")
        return False

    try:
        group_id_int = abs(int(group_id))
    except Exception as e:
        print(f"Ошибка парсинга VK_GROUP_ID: {e}")
        return False

    print(f"Публикация поста во ВКонтакте в группу ID: {group_id_int}...")

    attachments: list[str] = []

    # Собираем список изображений (поддержка одиночного image_path или карусели 1–4 слайдов)
    candidate_images: list[Path] = []
    if image_paths:
        candidate_images.extend(Path(p) for p in image_paths if p)
    elif isinstance(image_path, (list, tuple)):
        candidate_images.extend(Path(p) for p in image_path if p)
    elif image_path:
        candidate_images.append(Path(image_path))

    existing_images = [p for p in candidate_images if p.exists()][:4]
    if existing_images:
        if not config.VK_USER_TOKEN:
            print(
                "⚠️ VK_USER_TOKEN не задан: загрузка фото через групповой VK_ACCESS_TOKEN обычно отклоняется VK с ошибкой 27."
            )
        for idx, img in enumerate(existing_images, start=1):
            try:
                if idx > 1:
                    time.sleep(0.8)
                print(f"[Фото {idx}/{len(existing_images)}] Загрузка на сервер ВК...")
                photo_attachment = _upload_single_wall_photo(img, group_id_int, upload_token)
                if photo_attachment:
                    attachments.append(photo_attachment)
                    print(f"✅ Фото прикреплено к посту: {photo_attachment}")
                else:
                    # Если первый слайд упал без единого успеха (возможен Error 27/5), прекращаем;
                    # если часть слайдов уже загружена, переходим к следующему слайду.
                    if idx == 1 and not attachments and not config.VK_USER_TOKEN:
                        break
                    print(f"⚠️ Пропускаем слайд {idx}/{len(existing_images)} и переходим к следующему...")
                    continue
            except Exception as img_err:
                print(f"⚠️ Не удалось загрузить картинку в ВК ({img_err}).")
                continue

    # Прикрепление вертикального видео (если передано)
    if video_path and Path(video_path).exists():
        video_att = upload_vk_video(
            Path(video_path),
            video_title or "НейроСети 2026: разбор",
            description=formatted_text[:400],
            group_id_int=group_id_int,
            upload_token=upload_token,
        )
        if video_att:
            attachments.append(video_att)

    # Создание интерактивного опроса (если поддерживается токеном; при Error 27 пробуем upload_token)
    if poll_question and poll_options:
        poll_attachment = create_vk_poll(
            poll_question,
            poll_options,
            group_id_int,
            post_token,
            fallback_user_token=upload_token,
        )
        if poll_attachment:
            attachments.append(poll_attachment)

    try:
        print("Создание записи на стене ВК...")
        post_url = "https://api.vk.com/method/wall.post"
        post_params = {
            "owner_id": -group_id_int,
            "from_group": 1,
            "message": formatted_text,
            "access_token": post_token,
            "v": "5.131",
        }
        if attachments:
            post_params["attachments"] = ",".join(attachments)

        post_res = requests.post(post_url, data=post_params, timeout=20)
        post_res.raise_for_status()
        post_data = post_res.json()

        # Обработка Flood control (код 9) с повтором
        if "error" in post_data and post_data["error"].get("error_code") == 9:
            print("⚠️ VK API Flood control. Ожидание 6 секунд перед повторной попыткой публикации...")
            time.sleep(6.0)
            post_res = requests.post(post_url, data=post_params, timeout=20)
            post_data = post_res.json()

        if "error" in post_data:
            _handle_vk_api_error("wall.post", post_data["error"], using_user_token=False)
            return False

        print(f"🎉 Пост успешно опубликован в ВК! ID записи: {post_data['response']['post_id']}")
        return True

    except Exception as e:
        print(f"Ошибка при публикации записи на стене ВК: {e}")
        return False
