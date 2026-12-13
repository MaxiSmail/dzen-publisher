import test from "node:test";
import assert from "node:assert/strict";
import { handleRequest, classifyMembershipResponse } from "../src/index.mjs";
import { PACKS } from "../src/catalog.mjs";

const TEST_ENV = {
  TELEGRAM_BOT_TOKEN: "123456:TEST_TOKEN_DO_NOT_USE",
  BOT_WEBHOOK_SECRET: "super-secret-webhook-header",
  TARGET_CHANNEL: "@neuro_tech2026",
  CATALOG_BASE_URL: "https://github.com/MaxiSmail/neuro-prompts-catalog",
  CONTACT_HANDLE: "@Maks61921",
};

function createMockFetch(memberResolver) {
  const calls = [];

  const mockFetch = async (url, init = {}) => {
    const parsedUrl = new URL(url);
    const method = parsedUrl.pathname.split("/").pop();
    let payload = null;
    let isFormData = false;

    if (init.body instanceof FormData) {
      isFormData = true;
      payload = {};
      for (const [key, value] of init.body.entries()) {
        if (typeof value === "string") {
          payload[key] = value;
        } else {
          payload[key] = {
            name: value.name,
            type: value.type,
            text: await value.text(),
          };
        }
      }
    } else if (typeof init.body === "string") {
      payload = JSON.parse(init.body);
    }

    calls.push({ method, payload, isFormData });

    if (method === "getChatMember") {
      const resolved = await memberResolver(payload, calls);
      return new Response(JSON.stringify(resolved.body), {
        status: resolved.status ?? 200,
        headers: { "Content-Type": "application/json" },
      });
    }

    return new Response(JSON.stringify({ ok: true, result: { message_id: calls.length } }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };

  return { mockFetch, calls };
}

function makeWebhookRequest(update, secret = TEST_ENV.BOT_WEBHOOK_SECRET) {
  const headers = { "Content-Type": "application/json" };
  if (secret !== null) {
    headers["X-Telegram-Bot-Api-Secret-Token"] = secret;
  }
  return new Request("https://worker.example/webhook", {
    method: "POST",
    headers,
    body: JSON.stringify(update),
  });
}

test("GET /health returns 200 with channel and pack registry", async () => {
  const req = new Request("https://worker.example/health", { method: "GET" });
  const res = await handleRequest(req, TEST_ENV);
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.equal(body.ok, true);
  assert.equal(body.channel, "@neuro_tech2026");
  assert.deepEqual(body.packs.sort(), Object.keys(PACKS).sort());
});

test("POST /webhook rejects missing or invalid secret token with 403", async () => {
  const update = { update_id: 1, message: { chat: { id: 100 }, from: { id: 100 }, text: "/start" } };

  const missingSecretRes = await handleRequest(makeWebhookRequest(update, null), TEST_ENV);
  assert.equal(missingSecretRes.status, 403);

  const wrongSecretRes = await handleRequest(makeWebhookRequest(update, "wrong-secret"), TEST_ENV);
  assert.equal(wrongSecretRes.status, 403);
});

test("/start delivers flagship pack and .md attachment when user is subscribed", async () => {
  const { mockFetch, calls } = createMockFetch(async () => ({
    status: 200,
    body: { ok: true, result: { status: "member", user: { id: 777 } } },
  }));

  const update = {
    update_id: 2,
    message: {
      message_id: 10,
      chat: { id: 777, type: "private" },
      from: { id: 777, first_name: "Alex" },
      text: "/start",
    },
  };

  const res = await handleRequest(makeWebhookRequest(update), TEST_ENV, undefined, mockFetch);
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.equal(body.status, "delivered");
  assert.equal(body.packId, "prompts2026");

  assert.equal(calls[0].method, "getChatMember");
  assert.equal(calls[0].payload.chat_id, "@neuro_tech2026");
  assert.equal(calls[0].payload.user_id, 777);

  const msgCall = calls.find((c) => c.method === "sendMessage");
  assert.ok(msgCall, "sendMessage should be called");
  assert.match(msgCall.payload.text, /Подписка подтверждена/);
  assert.match(msgCall.payload.text, /https:\/\/github\.com\/MaxiSmail\/neuro-prompts-catalog/);
  assert.ok(!msgCall.payload.text.trim().endsWith("?"), "must not end with a question");

  const docCall = calls.find((c) => c.method === "sendDocument");
  assert.ok(docCall, "sendDocument should be called");
  assert.equal(docCall.isFormData, true);
  assert.equal(docCall.payload.document.name, "neuro-tech2026-quickstart.md");
  assert.match(docCall.payload.document.text, /НейроСети 2026/);
});

test("/start <pack_id> blocks non-member with subscribe URL and check_sub callback button", async () => {
  const { mockFetch, calls } = createMockFetch(async () => ({
    status: 200,
    body: { ok: true, result: { status: "left", user: { id: 888 } } },
  }));

  const update = {
    update_id: 3,
    message: {
      message_id: 11,
      chat: { id: 888, type: "private" },
      from: { id: 888 },
      text: "/start coding_pack",
    },
  };

  const res = await handleRequest(makeWebhookRequest(update), TEST_ENV, undefined, mockFetch);
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.equal(body.status, "subscription_required");
  assert.equal(body.packId, "coding_pack");

  assert.equal(calls.filter((c) => c.method === "sendDocument").length, 0);
  const msgCall = calls.find((c) => c.method === "sendMessage");
  assert.ok(msgCall);
  const buttons = msgCall.payload.reply_markup.inline_keyboard.flat();
  assert.ok(buttons.some((b) => b.url === "https://t.me/neuro_tech2026"));
  assert.ok(buttons.some((b) => b.callback_data === "check_sub:coding_pack"));
});

test("callback_query check_sub:<pack_id> re-verifies and delivers upon subscription", async () => {
  let subscribed = false;
  const { mockFetch, calls } = createMockFetch(async () => ({
    status: 200,
    body: { ok: true, result: { status: subscribed ? "member" : "left" } },
  }));

  const cbUpdate = {
    update_id: 4,
    callback_query: {
      id: "cb_1",
      from: { id: 999 },
      message: { message_id: 20, chat: { id: 999 } },
      data: "check_sub:coding_pack",
    },
  };

  // First click: still not subscribed
  const firstRes = await handleRequest(makeWebhookRequest(cbUpdate), TEST_ENV, undefined, mockFetch);
  assert.equal((await firstRes.json()).status, "subscription_required");
  const retryMsg = calls.find((c) => c.method === "sendMessage");
  assert.match(retryMsg.payload.text, /пока не обнаружена/);

  // Second click: user subscribed
  subscribed = true;
  calls.length = 0;
  const secondRes = await handleRequest(makeWebhookRequest(cbUpdate), TEST_ENV, undefined, mockFetch);
  const secondBody = await secondRes.json();
  assert.equal(secondBody.status, "delivered");
  assert.equal(secondBody.packId, "coding_pack");
  assert.ok(calls.some((c) => c.method === "answerCallbackQuery"));
  const docCall = calls.find((c) => c.method === "sendDocument");
  assert.equal(docCall.payload.document.name, "02-coding-architecture.md");
});

test("callback_query pack:<pack_id> switches packs for subscribed user", async () => {
  const { mockFetch, calls } = createMockFetch(async () => ({
    status: 200,
    body: { ok: true, result: { status: "administrator" } },
  }));

  const cbUpdate = {
    update_id: 5,
    callback_query: {
      id: "cb_2",
      from: { id: 555 },
      message: { message_id: 21, chat: { id: 555 } },
      data: "pack:business_pack",
    },
  };

  const res = await handleRequest(makeWebhookRequest(cbUpdate), TEST_ENV, undefined, mockFetch);
  const body = await res.json();
  assert.equal(body.status, "delivered");
  assert.equal(body.packId, "business_pack");

  const docCall = calls.find((c) => c.method === "sendDocument");
  assert.equal(docCall.payload.document.name, "03-business-analytics.md");
});

test("/packs lists all packs with inline selection keyboard", async () => {
  const { mockFetch, calls } = createMockFetch(async () => ({
    status: 200,
    body: { ok: true, result: { status: "member" } },
  }));

  const update = {
    update_id: 6,
    message: {
      message_id: 30,
      chat: { id: 321 },
      from: { id: 321 },
      text: "/packs",
    },
  };

  const res = await handleRequest(makeWebhookRequest(update), TEST_ENV, undefined, mockFetch);
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.equal(body.handled, "packs");
  const msgCall = calls.find((c) => c.method === "sendMessage");
  assert.match(msgCall.payload.text, /Каталог наборов/);
  const callbacks = msgCall.payload.reply_markup.inline_keyboard
    .flat()
    .map((b) => b.callback_data)
    .filter(Boolean);
  assert.equal(callbacks.length, 5);
});

test("getChatMember Telegram API error triggers graceful fallback without throwing 500", async () => {
  const { mockFetch, calls } = createMockFetch(async () => ({
    status: 403,
    body: { ok: false, error_code: 403, description: "Forbidden: bot is not a member of the channel chat" },
  }));

  const update = {
    update_id: 7,
    message: {
      message_id: 40,
      chat: { id: 444 },
      from: { id: 444 },
      text: "/start automation_agents",
    },
  };

  const res = await handleRequest(makeWebhookRequest(update), TEST_ENV, undefined, mockFetch);
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.equal(body.status, "fallback");
  assert.match(body.reason, /bot is not a member/);

  const msgCall = calls.find((c) => c.method === "sendMessage");
  assert.ok(msgCall);
  assert.match(msgCall.payload.text, /https:\/\/github\.com\/MaxiSmail\/neuro-prompts-catalog/);
  assert.match(msgCall.payload.text, /@neuro_tech2026/);
});

test("classifyMembershipResponse handles edge statuses accurately", () => {
  assert.equal(classifyMembershipResponse({ ok: true, status: 200, result: { status: "creator" } }).state, "subscribed");
  assert.equal(classifyMembershipResponse({ ok: true, status: 200, result: { status: "restricted", is_member: true } }).state, "subscribed");
  assert.equal(classifyMembershipResponse({ ok: true, status: 200, result: { status: "restricted", is_member: false } }).state, "not_subscribed");
  assert.equal(classifyMembershipResponse({ ok: true, status: 200, result: { status: "kicked" } }).state, "not_subscribed");
  assert.equal(
    classifyMembershipResponse({
      ok: false,
      status: 400,
      result: null,
      errorCode: 400,
      description: "Bad Request: user not found",
    }).state,
    "not_subscribed",
  );
  assert.equal(
    classifyMembershipResponse({
      ok: false,
      status: 400,
      result: null,
      errorCode: 400,
      description: "Bad Request: chat not found",
    }).state,
    "api_error",
  );
});
