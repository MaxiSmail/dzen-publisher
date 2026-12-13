/**
 * Cloudflare Worker Telegram Bot for @neuro_tech2026.
 * Verifies channel subscription and delivers curated AI prompt packs 24/7.
 */

import {
  DEFAULT_CATALOG_BASE_URL,
  PACKS,
  buildOtherPacksKeyboard,
  buildPackMarkdownDocument,
  buildSubscriptionGateKeyboard,
  escapeHtml,
  formatPackDeliveryMessage,
  resolvePack,
} from "./catalog.mjs";
import {
  answerCallbackQuery,
  getChatMember,
  sendDocument,
  sendMessage,
} from "./telegram.mjs";

const DEFAULT_TARGET_CHANNEL = "@neuro_tech2026";
const DEFAULT_CONTACT_HANDLE = "@Maks61921";

const SUBSCRIBED_STATUSES = new Set(["member", "administrator", "creator"]);
const NON_MEMBER_STATUSES = new Set(["left", "kicked"]);

/**
 * Create a JSON HTTP Response.
 *
 * @param {unknown} body
 * @param {number} [status]
 * @returns {Response}
 */
function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
    },
  });
}

/**
 * Derive public t.me URL and display handle from TARGET_CHANNEL env value.
 *
 * @param {string|undefined} rawChannel
 * @returns {{channelId: string, channelHandle: string, channelUrl: string}}
 */
function resolveChannelConfig(rawChannel) {
  const trimmed = String(rawChannel || DEFAULT_TARGET_CHANNEL).trim();
  if (trimmed.startsWith("@")) {
    const slug = trimmed.slice(1);
    return {
      channelId: trimmed,
      channelHandle: trimmed,
      channelUrl: `https://t.me/${slug}`,
    };
  }
  return {
    channelId: trimmed,
    channelHandle: DEFAULT_TARGET_CHANNEL,
    channelUrl: "https://t.me/neuro_tech2026",
  };
}

/**
 * Determine subscription state from a getChatMember response.
 * Distinguishes definite non-membership from channel/admin configuration errors.
 *
 * @param {{ok: boolean, status: number, result: any, errorCode?: number, description?: string}} response
 * @returns {{state: "subscribed"|"not_subscribed"|"api_error", reason?: string}}
 */
export function classifyMembershipResponse(response) {
  if (response.ok && response.result) {
    const memberStatus = String(response.result.status || "").toLowerCase();
    if (SUBSCRIBED_STATUSES.has(memberStatus)) {
      return { state: "subscribed" };
    }
    if (memberStatus === "restricted") {
      return response.result.is_member === true
        ? { state: "subscribed" }
        : { state: "not_subscribed" };
    }
    if (NON_MEMBER_STATUSES.has(memberStatus)) {
      return { state: "not_subscribed" };
    }
    return { state: "not_subscribed" };
  }

  const desc = String(response.description || "").toLowerCase();
  if (
    response.errorCode === 400 &&
    (desc.includes("user not found") || desc.includes("participant_id_invalid"))
  ) {
    return { state: "not_subscribed", reason: response.description };
  }

  return {
    state: "api_error",
    reason: response.description || `Telegram API error ${response.errorCode ?? response.status}`,
  };
}

/**
 * Parse a Telegram /command string into normalized command and payload arguments.
 *
 * @param {string} text
 * @returns {{command: string, payload: string}}
 */
function parseCommand(text) {
  const trimmed = String(text || "").trim();
  if (!trimmed.startsWith("/")) {
    return { command: "", payload: "" };
  }
  const spaceIndex = trimmed.search(/\s/);
  const rawHead = spaceIndex === -1 ? trimmed : trimmed.slice(0, spaceIndex);
  const payload = spaceIndex === -1 ? "" : trimmed.slice(spaceIndex + 1).trim();
  const command = rawHead.split("@")[0].toLowerCase();
  return { command, payload };
}

/**
 * Deliver a prompt pack (structured guide message + .md attachment + pack switcher).
 */
async function deliverPack(token, chatId, pack, env, fetchImpl, unknownPayloadNote = false) {
  const catalogBaseUrl = env.CATALOG_BASE_URL || DEFAULT_CATALOG_BASE_URL;
  const keyboard = buildOtherPacksKeyboard(pack.id, catalogBaseUrl);
  const guideHtml = formatPackDeliveryMessage(pack, {
    catalogBaseUrl,
    unknownPayloadNote,
  });

  const msgResult = await sendMessage(
    token,
    chatId,
    guideHtml,
    { reply_markup: keyboard },
    fetchImpl,
  );

  const mdContent = buildPackMarkdownDocument(pack, catalogBaseUrl);
  const docCaption = `📎 <b>${escapeHtml(pack.shortLabel)}</b> — файл-шпаргалка для сохранения`;
  const docResult = await sendDocument(
    token,
    chatId,
    pack.attachmentName,
    mdContent,
    docCaption,
    {},
    fetchImpl,
  );

  return { msgResult, docResult };
}

/**
 * Send subscription gate prompting the user to join the channel.
 */
async function sendSubscriptionGate(token, chatId, pack, channelCfg, isRetry, fetchImpl) {
  const keyboard = buildSubscriptionGateKeyboard(
    pack.id,
    channelCfg.channelUrl,
    channelCfg.channelHandle,
  );

  const text = isRetry
    ? `⏳ <b>Подписка на ${escapeHtml(channelCfg.channelHandle)} пока не обнаружена</b>\n\n` +
      `Откройте канал по кнопке ниже, нажмите «Подписаться» и затем повторно нажмите «Я подписался — забрать материалы».\n\n` +
      `Выбранный набор: <b>${escapeHtml(pack.title)}</b>`
    : `📦 <b>Доступ к набору: ${escapeHtml(pack.title)}</b>\n\n` +
      `Материалы бесплатны для подписчиков канала <b>${escapeHtml(channelCfg.channelHandle)}</b>.\n\n` +
      `1. Перейдите по кнопке и подпишитесь на канал.\n` +
      `2. Вернитесь сюда и нажмите «Я подписался — забрать материалы».`;

  return sendMessage(token, chatId, text, { reply_markup: keyboard }, fetchImpl);
}

/**
 * Send graceful fallback when getChatMember fails due to channel/bot permissions or API outage.
 */
async function sendMembershipErrorFallback(token, chatId, pack, channelCfg, env, reason, fetchImpl) {
  const catalogBaseUrl = String(env.CATALOG_BASE_URL || DEFAULT_CATALOG_BASE_URL).replace(/\/+$/, "");
  const contactHandle = env.CONTACT_HANDLE || DEFAULT_CONTACT_HANDLE;

  console.warn("getChatMember failed; serving graceful fallback", {
    channel: channelCfg.channelId,
    packId: pack.id,
    reason,
  });

  const text =
    `⚠️ <b>Временная задержка проверки подписки</b>\n\n` +
    `Сейчас Telegram API не вернул статус участника канала ${escapeHtml(channelCfg.channelHandle)}.\n\n` +
    `Вы можете открыть полную базу промптов напрямую в публичном каталоге на GitHub или повторить проверку через минуту:\n` +
    `• Каталог: <a href="${escapeHtml(catalogBaseUrl)}">${escapeHtml(catalogBaseUrl)}</a>\n` +
    `• Канал: <a href="${escapeHtml(channelCfg.channelUrl)}">${escapeHtml(channelCfg.channelHandle)}</a>\n` +
    `• Связь с администратором: ${escapeHtml(contactHandle)}`;

  const replyMarkup = {
    inline_keyboard: [
      [{ text: "Открыть каталог на GitHub", url: catalogBaseUrl }],
      [{ text: `Канал ${channelCfg.channelHandle}`, url: channelCfg.channelUrl }],
      [{ text: "Повторить проверку", callback_data: `check_sub:${pack.id}` }],
    ],
  };

  return sendMessage(token, chatId, text, { reply_markup: replyMarkup }, fetchImpl);
}

/**
 * Handle subscription verification and action routing for a user & pack.
 */
async function handlePackAccess({
  token,
  chatId,
  userId,
  pack,
  env,
  fetchImpl,
  isRetry = false,
  unknownPayloadNote = false,
}) {
  const channelCfg = resolveChannelConfig(env.TARGET_CHANNEL);
  const memberResp = await getChatMember(token, channelCfg.channelId, userId, fetchImpl);
  const verdict = classifyMembershipResponse(memberResp);

  if (verdict.state === "subscribed") {
    await deliverPack(token, chatId, pack, env, fetchImpl, unknownPayloadNote);
    return { status: "delivered", packId: pack.id };
  }

  if (verdict.state === "not_subscribed") {
    await sendSubscriptionGate(token, chatId, pack, channelCfg, isRetry, fetchImpl);
    return { status: "subscription_required", packId: pack.id };
  }

  await sendMembershipErrorFallback(
    token,
    chatId,
    pack,
    channelCfg,
    env,
    verdict.reason || "unknown",
    fetchImpl,
  );
  return { status: "fallback", packId: pack.id, reason: verdict.reason };
}

/**
 * Process an incoming Telegram Update payload.
 */
async function processUpdate(update, env, fetchImpl) {
  const token = env.TELEGRAM_BOT_TOKEN;

  if (update.callback_query) {
    const cq = update.callback_query;
    const data = String(cq.data || "");
    const userId = cq.from?.id;
    const chatId = cq.message?.chat?.id ?? userId;

    if (data.startsWith("check_sub:") || data.startsWith("pack:")) {
      const isRetry = data.startsWith("check_sub:");
      const rawPackId = data.slice(data.indexOf(":") + 1);
      const { pack } = resolvePack(rawPackId);

      await answerCallbackQuery(
        token,
        cq.id,
        isRetry ? "Проверяю подписку..." : "Открываю выбранный пак...",
        false,
        fetchImpl,
      );

      if (!chatId || !userId) {
        return { ok: true, handled: "callback_missing_ids" };
      }

      const outcome = await handlePackAccess({
        token,
        chatId,
        userId,
        pack,
        env,
        fetchImpl,
        isRetry,
      });
      return { ok: true, handled: "callback_query", ...outcome };
    }

    await answerCallbackQuery(token, cq.id, "", false, fetchImpl);
    return { ok: true, handled: "callback_ignored" };
  }

  if (update.message && typeof update.message.text === "string") {
    const msg = update.message;
    const chatId = msg.chat?.id;
    const userId = msg.from?.id ?? chatId;
    if (!chatId || !userId) {
      return { ok: true, handled: "message_missing_ids" };
    }

    const { command, payload } = parseCommand(msg.text);
    const channelCfg = resolveChannelConfig(env.TARGET_CHANNEL);

    if (command === "/start") {
      const { pack, matchedExact } = resolvePack(payload);
      const outcome = await handlePackAccess({
        token,
        chatId,
        userId,
        pack,
        env,
        fetchImpl,
        isRetry: false,
        unknownPayloadNote: Boolean(payload) && !matchedExact,
      });
      return { ok: true, handled: "start", ...outcome };
    }

    if (command === "/packs" || command === "/catalog") {
      const catalogBaseUrl = env.CATALOG_BASE_URL || DEFAULT_CATALOG_BASE_URL;
      const listLines = Object.values(PACKS)
        .map((p) => `• <b>${escapeHtml(p.shortLabel)}</b> — ${escapeHtml(p.summary)}`)
        .join("\n");

      await sendMessage(
        token,
        chatId,
        `📚 <b>Каталог наборов «НейроСети 2026»</b>\n\n${listLines}\n\n` +
          `Выберите нужный набор кнопкой ниже (проверка подписки на ${escapeHtml(channelCfg.channelHandle)} выполняется автоматически).`,
        { reply_markup: buildOtherPacksKeyboard("", catalogBaseUrl) },
        fetchImpl,
      );
      return { ok: true, handled: "packs" };
    }

    await sendMessage(
      token,
      chatId,
      `🤖 Бот выдачи материалов канала <b>${escapeHtml(channelCfg.channelHandle)}</b>.\n\n` +
        `Используйте команду /start для получения базового комплекта или /packs для просмотра всех тематических наборов.`,
      {},
      fetchImpl,
    );
    return { ok: true, handled: "help" };
  }

  return { ok: true, handled: "ignored_update" };
}

/**
 * Cloudflare Worker fetch entrypoint.
 *
 * @param {Request} request
 * @param {Record<string, string>} env
 * @param {unknown} [_ctx]
 * @param {typeof fetch} [fetchImpl]
 * @returns {Promise<Response>}
 */
export async function handleRequest(request, env = {}, _ctx = undefined, fetchImpl = globalThis.fetch) {
  const url = new URL(request.url);
  const channelCfg = resolveChannelConfig(env.TARGET_CHANNEL);

  if (url.pathname === "/health" || url.pathname === "/") {
    if (request.method !== "GET" && request.method !== "HEAD") {
      return jsonResponse({ ok: false, error: "Method not allowed" }, 405);
    }
    return jsonResponse({
      ok: true,
      service: "neuro-tech2026-bot",
      channel: channelCfg.channelHandle,
      packs: Object.keys(PACKS),
    });
  }

  if (url.pathname === "/webhook") {
    if (request.method !== "POST") {
      return jsonResponse({ ok: false, error: "Method not allowed" }, 405);
    }

    const expectedSecret = env.BOT_WEBHOOK_SECRET;
    if (expectedSecret) {
      const providedSecret = request.headers.get("X-Telegram-Bot-Api-Secret-Token");
      if (!providedSecret || providedSecret !== expectedSecret) {
        return jsonResponse({ ok: false, error: "Unauthorized webhook secret" }, 403);
      }
    }

    if (!env.TELEGRAM_BOT_TOKEN) {
      return jsonResponse({ ok: false, error: "TELEGRAM_BOT_TOKEN is not configured" }, 500);
    }

    let update;
    try {
      update = await request.json();
    } catch {
      return jsonResponse({ ok: false, error: "Invalid JSON payload" }, 400);
    }

    if (!update || typeof update !== "object") {
      return jsonResponse({ ok: false, error: "Update payload must be an object" }, 400);
    }

    const result = await processUpdate(update, env, fetchImpl);
    return jsonResponse(result, 200);
  }

  return jsonResponse({ ok: false, error: "Not found" }, 404);
}

export default {
  fetch(request, env, ctx) {
    return handleRequest(request, env, ctx, globalThis.fetch);
  },
};
