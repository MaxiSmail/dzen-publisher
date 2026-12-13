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


def _upload_single_wall_photo(image_file: Path, group_id_int: int, upload_token: str) -> Optional[str]:
    """Загружает одно изображение на стену группы VK и возвращает строку вложения photoX_Y."""
    using_user = bool(config.VK_USER_TOKEN and upload_token == config.VK_USER_TOKEN)
    upload_server_url = "https://api.vk.com/method/photos.getWallUploadServer"
    params = {
        "group_id": group_id_int,
        "access_token": upload_token,
        "v": "5.131",
    }
    res = requests.get(upload_server_url, params=params, timeout=20)
    res.raise_for_status()
    server_data = res.json()

    if "error" in server_data:
        _handle_vk_api_error("photos.getWallUploadServer", server_data["error"], using_user_token=using_user)
        return None

    if "response" not in server_data:
        return None

    upload_url = server_data["response"]["upload_url"]
    with open(image_file, "rb") as f:
        upload_res = requests.post(upload_url, files={"photo": f}, timeout=30)
    upload_res.raise_for_status()
    upload_data = upload_res.json()

    save_photo_url = "https://api.vk.com/method/photos.saveWallPhoto"
    save_params = {
        "group_id": group_id_int,
        "server": upload_data["server"],
        "photo": upload_data["photo"],
        "hash": upload_data["hash"],
        "access_token": upload_token,
        "v": "5.131",
    }
    save_res = requests.post(save_photo_url, data=save_params, timeout=20)
    save_res.raise_for_status()
    save_data = save_res.json()

    if "response" in save_data and len(save_data["response"]) > 0:
        photo_info = save_data["response"][0]
        return f"photo{photo_info['owner_id']}_{photo_info['id']}"
    if "error" in save_data:
        _handle_vk_api_error("photos.saveWallPhoto", save_data["error"], using_user_token=using_user)
    return None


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
                print(f"[Фото {idx}/{len(existing_images)}] Загрузка на сервер ВК...")
                photo_attachment = _upload_single_wall_photo(img, group_id_int, upload_token)
                if photo_attachment:
                    attachments.append(photo_attachment)
                    print(f"✅ Фото прикреплено к посту: {photo_attachment}")
                else:
                    # Если первый слайд упал с Error 27, не спамим последующими попытками с тем же токеном
                    break
            except Exception as img_err:
                print(f"⚠️ Не удалось загрузить картинку в ВК ({img_err}).")
                break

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
