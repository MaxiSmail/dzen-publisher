# Telegram-бот выдачи лид-магнитов «НейроСети 2026» (Cloudflare Workers)

Бесплатный 24/7 Telegram-бот [@OtchetDzenBot](https://t.me/OtchetDzenBot?start=prompts2026) на Cloudflare Workers для канала [@neuro_tech2026](https://t.me/neuro_tech2026). Проверяет подписку на канал через `getChatMember` и автоматически выдаёт практические наборы промптов из публичного каталога [MaxiSmail/neuro-prompts-catalog](https://github.com/MaxiSmail/neuro-prompts-catalog).

- **Рабочий бот в Telegram:** [@OtchetDzenBot](https://t.me/OtchetDzenBot?start=prompts2026)
- **Развёрнутый Cloudflare Worker:** `https://neuro-tech2026-bot.maksimeryshev609.workers.dev` (`GET /health`, `POST /webhook`)

## Возможности

- **Deep-link выдача по темам:**
  - `/start` или `/start prompts2026` — базовый комплект «НейроСети 2026»
  - `/start automation_agents` — Пак 01 (ИИ-агенты и автоматизация)
  - `/start coding_pack` — Пак 02 (Разработка и архитектура)
  - `/start business_pack` — Пак 03 (Бизнес-аналитика и КП)
  - `/start content_pack` — Пак 04 (Экспертная редакция и фактчекинг)
- **Проверка подписки:** `getChatMember` по каналу `TARGET_CHANNEL` (`@neuro_tech2026`). При отсутствии подписки выводит кнопку перехода в канал и кнопку повторной проверки (`check_sub:<pack_id>`).
- **Двойная выдача:** структурированное HTML-сообщение с быстрым шаблоном и кнопками других паков + файл `.md` через `sendDocument`.
- **Отказоустойчивость:** при ошибке Telegram API (например, бот не добавлен администратором в канал) возвращает аккуратный fallback с прямой ссылкой на каталог, не падая с HTTP 500.
- **Healthcheck:** `GET /health` возвращает статус воркера и список доступных паков.

## Переменные и секреты

В `wrangler.toml` задаются только публичные переменные (`TARGET_CHANNEL`, `CATALOG_BASE_URL`, `CONTACT_HANDLE`). Все токены хранятся строго в Cloudflare Secrets:

```bash
cd Программирование/neuro_tg_bot_worker

# Токен бота от @BotFather
npx wrangler secret put TELEGRAM_BOT_TOKEN

# Секретная строка для заголовка X-Telegram-Bot-Api-Secret-Token (рекомендуется)
npx wrangler secret put BOT_WEBHOOK_SECRET

# Необязательно: переопределить канал или базовый URL каталога
# npx wrangler secret put TARGET_CHANNEL
# npx wrangler secret put CATALOG_BASE_URL
```

## Предварительные требования в Telegram

1. Добавить бота **администратором** в канал `@neuro_tech2026` (достаточно минимальных прав для просмотра списка участников, чтобы работал `getChatMember`).
2. После деплоя воркера привязать webhook:

```bash
curl -X POST "https://api.telegram.org/bot<TELEGRAM_BOT_TOKEN>/setWebhook" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://<WORKER_SUBDOMAIN>.workers.dev/webhook",
    "secret_token": "<BOT_WEBHOOK_SECRET>",
    "allowed_updates": ["message", "callback_query"]
  }'
```

## Локальное тестирование и деплой

```bash
# Запуск unit-тестов (Node.js >= 20, встроенный node --test)
node --test test/*.test.mjs

# Локальный запуск dev-сервера Wrangler
npx wrangler dev

# Деплой в Cloudflare Workers
npx wrangler deploy
```
