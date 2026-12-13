/**
 * Telegram Bot API client for Cloudflare Workers.
 * Uses native fetch and FormData without external dependencies.
 */

const TELEGRAM_API_ORIGIN = "https://api.telegram.org";

/**
 * Call a Telegram Bot API JSON method safely without throwing on API 4xx/5xx responses.
 *
 * @param {string} token - Bot token from Worker secrets.
 * @param {string} method - Telegram Bot API method name.
 * @param {Record<string, unknown>} payload - JSON body payload.
 * @param {typeof fetch} [fetchImpl] - Fetch implementation (injectable for tests).
 * @returns {Promise<{ok: boolean, status: number, result: any, errorCode?: number, description?: string}>}
 */
export async function callTelegramApi(token, method, payload, fetchImpl = globalThis.fetch) {
  const url = `${TELEGRAM_API_ORIGIN}/bot${token}/${method}`;
  try {
    const response = await fetchImpl(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    });

    const rawText = await response.text();
    let parsed = null;
    try {
      parsed = rawText ? JSON.parse(rawText) : null;
    } catch {
      parsed = null;
    }

    if (!response.ok || !parsed || parsed.ok !== true) {
      return {
        ok: false,
        status: response.status,
        result: null,
        errorCode: parsed?.error_code ?? response.status,
        description: parsed?.description ?? (rawText || `HTTP ${response.status}`),
      };
    }

    return {
      ok: true,
      status: response.status,
      result: parsed.result,
    };
  } catch (error) {
    return {
      ok: false,
      status: 0,
      result: null,
      errorCode: 0,
      description: error instanceof Error ? error.message : String(error),
    };
  }
}

/**
 * Verify user membership status in the target Telegram channel.
 *
 * @param {string} token
 * @param {string|number} chatId - Channel username (e.g. "@neuro_tech2026") or numeric ID.
 * @param {number|string} userId
 * @param {typeof fetch} [fetchImpl]
 */
export async function getChatMember(token, chatId, userId, fetchImpl = globalThis.fetch) {
  return callTelegramApi(
    token,
    "getChatMember",
    {
      chat_id: chatId,
      user_id: userId,
    },
    fetchImpl,
  );
}

/**
 * Send an HTML-formatted message with optional inline keyboard.
 *
 * @param {string} token
 * @param {number|string} chatId
 * @param {string} text
 * @param {Record<string, unknown>} [options]
 * @param {typeof fetch} [fetchImpl]
 */
export async function sendMessage(token, chatId, text, options = {}, fetchImpl = globalThis.fetch) {
  const payload = {
    chat_id: chatId,
    text,
    parse_mode: "HTML",
    disable_web_page_preview: true,
    ...options,
  };
  return callTelegramApi(token, "sendMessage", payload, fetchImpl);
}

/**
 * Upload and send a text/markdown document using multipart FormData.
 *
 * @param {string} token
 * @param {number|string} chatId
 * @param {string} filename
 * @param {string} content
 * @param {string} [caption]
 * @param {Record<string, unknown>} [options]
 * @param {typeof fetch} [fetchImpl]
 */
export async function sendDocument(
  token,
  chatId,
  filename,
  content,
  caption = "",
  options = {},
  fetchImpl = globalThis.fetch,
) {
  const url = `${TELEGRAM_API_ORIGIN}/bot${token}/sendDocument`;
  try {
    const form = new FormData();
    form.append("chat_id", String(chatId));
    if (caption) {
      form.append("caption", caption);
      form.append("parse_mode", "HTML");
    }
    if (options.reply_markup) {
      form.append("reply_markup", JSON.stringify(options.reply_markup));
    }

    const blob = new Blob([content], { type: "text/markdown; charset=utf-8" });
    form.append("document", blob, filename);

    const response = await fetchImpl(url, {
      method: "POST",
      body: form,
    });

    const rawText = await response.text();
    let parsed = null;
    try {
      parsed = rawText ? JSON.parse(rawText) : null;
    } catch {
      parsed = null;
    }

    if (!response.ok || !parsed || parsed.ok !== true) {
      return {
        ok: false,
        status: response.status,
        result: null,
        errorCode: parsed?.error_code ?? response.status,
        description: parsed?.description ?? (rawText || `HTTP ${response.status}`),
      };
    }

    return {
      ok: true,
      status: response.status,
      result: parsed.result,
    };
  } catch (error) {
    return {
      ok: false,
      status: 0,
      result: null,
      errorCode: 0,
      description: error instanceof Error ? error.message : String(error),
    };
  }
}

/**
 * Answer a Telegram callback_query so the client spinner closes promptly.
 *
 * @param {string} token
 * @param {string} callbackQueryId
 * @param {string} [text]
 * @param {boolean} [showAlert]
 * @param {typeof fetch} [fetchImpl]
 */
export async function answerCallbackQuery(
  token,
  callbackQueryId,
  text = "",
  showAlert = false,
  fetchImpl = globalThis.fetch,
) {
  const payload = {
    callback_query_id: callbackQueryId,
    show_alert: showAlert,
  };
  if (text) {
    payload.text = text;
  }
  return callTelegramApi(token, "answerCallbackQuery", payload, fetchImpl);
}
