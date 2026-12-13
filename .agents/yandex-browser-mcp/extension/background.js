const BRIDGE_WS_URL = "ws://127.0.0.1:9333/extension";
const BRIDGE_HTTP_BASE = "http://127.0.0.1:9333";
const KEEPALIVE_ALARM = "ag_bridge_keepalive";
const MAX_CONSOLE_LOGS = 1000;

let ws = null;
let reconnectTimer = null;
let isConnecting = false;
let httpPollActive = false;
let connectionStatus = "disconnected";
let lastError = "";
const attachedDebugTabs = new Set();
const consoleLogs = [];

function updateBadge(connected) {
  connectionStatus = connected ? "connected" : "disconnected";
  try {
    chrome.action.setBadgeText({ text: connected ? "ON" : "OFF" });
    chrome.action.setBadgeBackgroundColor({ color: connected ? "#16a34a" : "#64748b" });
  } catch {
    // Ignore badge API errors during shutdown
  }
}

function pushConsoleLog(entry) {
  consoleLogs.push(entry);
  if (consoleLogs.length > MAX_CONSOLE_LOGS) {
    consoleLogs.shift();
  }
}

chrome.debugger.onEvent.addListener((source, method, params) => {
  if (method === "Runtime.consoleAPICalled") {
    const text = (params.args || [])
      .map((a) => (a.value !== undefined ? String(a.value) : a.description || a.type || ""))
      .join(" ");
    const frame = params.stackTrace?.callFrames?.[0];
    pushConsoleLog({
      timestamp: new Date().toISOString(),
      type: params.type === "warning" ? "warn" : (params.type || "log"),
      text,
      location: frame ? `${frame.url}:${frame.lineNumber}` : undefined,
      tabId: source.tabId
    });
  } else if (method === "Runtime.exceptionThrown") {
    const details = params.exceptionDetails || {};
    pushConsoleLog({
      timestamp: new Date().toISOString(),
      type: "error",
      text: details.exception?.description || details.text || "Uncaught exception",
      location: details.url ? `${details.url}:${details.lineNumber || 0}` : undefined,
      tabId: source.tabId
    });
  }
});

chrome.debugger.onDetach.addListener((source) => {
  if (source?.tabId !== undefined) {
    attachedDebugTabs.delete(source.tabId);
  }
});

async function ensureDebugger(tabId) {
  if (attachedDebugTabs.has(tabId)) return;
  try {
    await chrome.debugger.attach({ tabId }, "1.3");
    attachedDebugTabs.add(tabId);
    await chrome.debugger.sendCommand({ tabId }, "Runtime.enable");
  } catch (err) {
    const msg = String(err?.message || err || "");
    if (msg.includes("Another debugger is already attached")) {
      attachedDebugTabs.add(tabId);
      return;
    }
    throw new Error(`Не удалось подключить отладчик к вкладке ${tabId}: ${msg}`);
  }
}

async function getSortedTabs() {
  const tabs = await chrome.tabs.query({});
  return tabs.sort((a, b) => (a.windowId - b.windowId) || (a.index - b.index));
}

async function resolveTab(tabIndex) {
  const tabs = await getSortedTabs();
  if (tabs.length === 0) {
    const created = await chrome.tabs.create({ url: "about:blank" });
    return { tab: created, index: 0, total: 1 };
  }

  if (tabIndex !== undefined && tabIndex !== null) {
    if (tabIndex < 0 || tabIndex >= tabs.length) {
      throw new Error(`Вкладка с индексом ${tabIndex} не найдена. Доступно вкладок: ${tabs.length}`);
    }
    return { tab: tabs[tabIndex], index: tabIndex, total: tabs.length };
  }

  const activeTabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  const active = activeTabs[0] || tabs[tabs.length - 1];
  const idx = Math.max(0, tabs.findIndex((t) => t.id === active.id));
  return { tab: active, index: idx, total: tabs.length };
}

function assertScriptableUrl(url) {
  if (!url) return;
  const blocked = ["chrome://", "browser://", "devtools://", "edge://", "chrome-extension://"];
  if (blocked.some((prefix) => url.startsWith(prefix))) {
    throw new Error(`Системная страница (${url}) защищена браузером. Сначала перейдите на обычный http/https сайт.`);
  }
}

async function runInTab(tabId, func, args = []) {
  const tab = await chrome.tabs.get(tabId);
  assertScriptableUrl(tab.url || "");
  const results = await chrome.scripting.executeScript({
    target: { tabId },
    func,
    args
  });
  if (!results || results.length === 0) {
    throw new Error("Не удалось выполнить скрипт на странице");
  }
  const res = results[0].result;
  if (res && typeof res === "object" && res.__agError) {
    throw new Error(res.__agError);
  }
  return res;
}

async function navigateAndWait(tabId, url, timeoutMs = 30000) {
  return await new Promise((resolve, reject) => {
    let settled = false;
    const finish = (tab) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      clearTimeout(fallbackTimer);
      chrome.tabs.onUpdated.removeListener(onUpdated);
      resolve(tab);
    };

    const timer = setTimeout(async () => {
      try {
        const current = await chrome.tabs.get(tabId);
        if (current?.url && current.url !== "about:blank") {
          finish(current);
          return;
        }
      } catch {}
      if (!settled) {
        settled = true;
        chrome.tabs.onUpdated.removeListener(onUpdated);
        reject(new Error("Таймаут загрузки страницы"));
      }
    }, timeoutMs);

    const fallbackTimer = setTimeout(async () => {
      try {
        const current = await chrome.tabs.get(tabId);
        if (current?.status === "complete") {
          finish(current);
        }
      } catch {}
    }, 5000);

    function onUpdated(updatedId, changeInfo, tab) {
      if (updatedId === tabId && changeInfo.status === "complete") {
        finish(tab);
      }
    }

    chrome.tabs.onUpdated.addListener(onUpdated);
    chrome.tabs.update(tabId, { url }).catch((err) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        clearTimeout(fallbackTimer);
        chrome.tabs.onUpdated.removeListener(onUpdated);
        reject(err);
      }
    });
  });
}

async function waitForSelectorInTab(tabId, selector, timeoutMs = 30000, visible = true) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const found = await runInTab(
      tabId,
      (sel, needVisible) => {
        const el = document.querySelector(sel);
        if (!el) return false;
        if (!needVisible) return true;
        const style = window.getComputedStyle(el);
        const rect = el.getBoundingClientRect();
        return style.visibility !== "hidden" && style.display !== "none" && rect.width > 0 && rect.height > 0;
      },
      [selector, visible]
    );
    if (found) return true;
    await new Promise((r) => setTimeout(r, 200));
  }
  return false;
}

async function evaluateWithDebugger(tabId, script) {
  const tab = await chrome.tabs.get(tabId);
  assertScriptableUrl(tab.url || "");
  await ensureDebugger(tabId);

  const runExpr = async (expression) =>
    await chrome.debugger.sendCommand({ tabId }, "Runtime.evaluate", {
      expression,
      awaitPromise: true,
      returnByValue: true,
      userGesture: true
    });

  let resp = await runExpr(`(async () => (\n${script}\n))()`);
  if (resp?.exceptionDetails && String(resp.exceptionDetails.text || "").includes("SyntaxError")) {
    resp = await runExpr(`(async () => {\n${script}\n})()`);
  }

  if (resp?.exceptionDetails) {
    const msg =
      resp.exceptionDetails.exception?.description ||
      resp.exceptionDetails.text ||
      "Ошибка выполнения JS";
    throw new Error(msg);
  }
  return resp?.result?.value;
}

const KEY_CODE_MAP = {
  Enter: 13,
  Tab: 9,
  Escape: 27,
  Backspace: 8,
  Delete: 46,
  ArrowLeft: 37,
  ArrowUp: 38,
  ArrowRight: 39,
  ArrowDown: 40,
  Space: 32,
  " ": 32
};

async function handleRpcMethod(method, params = {}) {
  switch (method) {
    case "list_tabs": {
      const tabs = await getSortedTabs();
      return {
        tabs: tabs.map((t, index) => ({
          index,
          id: t.id,
          title: t.title || "",
          url: t.url || "",
          active: !!t.active
        }))
      };
    }

    case "navigate": {
      const { tab, index } = await resolveTab(params.tabIndex);
      const loaded = await navigateAndWait(tab.id, params.url, 25000);
      if (params.waitForSelector) {
        const ok = await waitForSelectorInTab(tab.id, params.waitForSelector, 30000, true);
        if (!ok) {
          throw new Error(`Элемент ${params.waitForSelector} не появился после перехода`);
        }
      }
      const finalTab = await chrome.tabs.get(tab.id);
      return {
        tabIndex: params.tabIndex ?? index,
        url: finalTab.url || params.url,
        title: finalTab.title || loaded?.title || ""
      };
    }

    case "click": {
      const { tab } = await resolveTab(params.tabIndex);
      const ok = await waitForSelectorInTab(tab.id, params.selector, 10000, true);
      if (!ok) throw new Error(`Элемент не найден или скрыт: ${params.selector}`);
      await runInTab(
        tab.id,
        (sel) => {
          const el = document.querySelector(sel);
          if (!el) return { __agError: `Элемент не найден: ${sel}` };
          el.scrollIntoView({ behavior: "instant", block: "center" });
          el.focus?.();
          el.dispatchEvent(new MouseEvent("mouseover", { bubbles: true, cancelable: true }));
          el.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
          el.dispatchEvent(new MouseEvent("mouseup", { bubbles: true, cancelable: true }));
          el.click();
          return true;
        },
        [params.selector]
      );
      return { clicked: params.selector };
    }

    case "type": {
      const { tab } = await resolveTab(params.tabIndex);
      const ok = await waitForSelectorInTab(tab.id, params.selector, 10000, true);
      if (!ok) throw new Error(`Поле ввода не найдено: ${params.selector}`);
      const delay = typeof params.delay === "number" ? params.delay : 0;
      await runInTab(
        tab.id,
        async (sel, text, charDelay) => {
          const el = document.querySelector(sel);
          if (!el) return { __agError: `Элемент не найден: ${sel}` };
          el.scrollIntoView({ behavior: "instant", block: "center" });
          el.focus();
          const setNativeValue = (node, val) => {
            const proto =
              node.tagName === "TEXTAREA"
                ? HTMLTextAreaElement.prototype
                : HTMLInputElement.prototype;
            const desc = Object.getOwnPropertyDescriptor(proto, "value");
            if (desc && desc.set) {
              desc.set.call(node, val);
            } else {
              node.value = val;
            }
          };

          if (el.isContentEditable) {
            el.textContent = (el.textContent || "") + text;
            el.dispatchEvent(new InputEvent("input", { bubbles: true, data: text }));
            return true;
          }

          if (charDelay > 0 && text.length <= 200) {
            let acc = el.value || "";
            for (const ch of text) {
              acc += ch;
              setNativeValue(el, acc);
              el.dispatchEvent(new KeyboardEvent("keydown", { key: ch, bubbles: true }));
              el.dispatchEvent(new InputEvent("input", { bubbles: true, data: ch }));
              el.dispatchEvent(new KeyboardEvent("keyup", { key: ch, bubbles: true }));
              await new Promise((r) => setTimeout(r, charDelay));
            }
          } else {
            setNativeValue(el, (el.value || "") + text);
            el.dispatchEvent(new InputEvent("input", { bubbles: true, data: text }));
          }
          el.dispatchEvent(new Event("change", { bubbles: true }));
          return true;
        },
        [params.selector, String(params.text), delay]
      );
      return { typed: params.selector };
    }

    case "scroll": {
      const { tab } = await resolveTab(params.tabIndex);
      const smooth = params.smooth !== false;
      const result = await runInTab(
        tab.id,
        (sel, direction, distance, isSmooth) => {
          const behavior = isSmooth ? "smooth" : "auto";
          if (sel) {
            const el = document.querySelector(sel);
            if (!el) return { __agError: `Элемент не найден: ${sel}` };
            el.scrollIntoView({ behavior, block: "center" });
            return { target: sel };
          }
          if (direction && typeof distance === "number") {
            const map = {
              down: [0, distance],
              up: [0, -distance],
              right: [distance, 0],
              left: [-distance, 0]
            };
            const [left, top] = map[direction] || [0, 0];
            window.scrollBy({ left, top, behavior });
            return { direction, distance };
          }
          return { __agError: "Необходимо указать либо selector, либо direction и distance" };
        },
        [params.selector || null, params.direction || null, params.distance ?? null, smooth]
      );
      return result;
    }

    case "get_text": {
      const { tab } = await resolveTab(params.tabIndex);
      if (params.selector) {
        await waitForSelectorInTab(tab.id, params.selector, 10000, false);
      }
      const text = await runInTab(
        tab.id,
        (sel) => {
          if (sel) {
            const el = document.querySelector(sel);
            if (!el) return { __agError: `Элемент не найден: ${sel}` };
            return el.innerText || el.textContent || "";
          }
          return document.body?.innerText || "";
        },
        [params.selector || null]
      );
      return { text };
    }

    case "get_html": {
      const { tab } = await resolveTab(params.tabIndex);
      if (params.selector) {
        await waitForSelectorInTab(tab.id, params.selector, 10000, false);
      }
      const html = await runInTab(
        tab.id,
        (sel, outer) => {
          if (sel) {
            const el = document.querySelector(sel);
            if (!el) return { __agError: `Элемент не найден: ${sel}` };
            return outer ? el.outerHTML : el.innerHTML;
          }
          return document.documentElement?.outerHTML || "";
        },
        [params.selector || null, !!params.outerHTML]
      );
      return { html };
    }

    case "get_attributes": {
      const { tab } = await resolveTab(params.tabIndex);
      await waitForSelectorInTab(tab.id, params.selector, 10000, false);
      const attrs = await runInTab(
        tab.id,
        (sel, attrList) => {
          const el = document.querySelector(sel);
          if (!el) return { __agError: `Элемент не найден: ${sel}` };
          const out = {};
          if (Array.isArray(attrList) && attrList.length > 0) {
            for (const name of attrList) {
              out[name] = el.getAttribute(name);
            }
          } else {
            for (const attr of Array.from(el.attributes)) {
              out[attr.name] = attr.value;
            }
          }
          return out;
        },
        [params.selector, params.attributes || null]
      );
      return { attributes: attrs };
    }

    case "get_console_logs": {
      const typeFilter = params.type || "all";
      const limit = typeof params.limit === "number" ? params.limit : 100;
      let logs = consoleLogs;
      if (params.tabIndex !== undefined) {
        const { tab } = await resolveTab(params.tabIndex);
        logs = logs.filter((l) => l.tabId === tab.id);
      }
      if (typeFilter !== "all") {
        logs = logs.filter((l) => l.type === typeFilter);
      }
      return { logs: logs.slice(-limit) };
    }

    case "hover": {
      const { tab } = await resolveTab(params.tabIndex);
      const ok = await waitForSelectorInTab(tab.id, params.selector, 10000, true);
      if (!ok) throw new Error(`Элемент не найден: ${params.selector}`);
      await runInTab(
        tab.id,
        (sel) => {
          const el = document.querySelector(sel);
          if (!el) return { __agError: `Элемент не найден: ${sel}` };
          el.scrollIntoView({ behavior: "instant", block: "center" });
          el.dispatchEvent(new MouseEvent("mouseover", { bubbles: true, cancelable: true }));
          el.dispatchEvent(new MouseEvent("mouseenter", { bubbles: false, cancelable: true }));
          el.dispatchEvent(new MouseEvent("mousemove", { bubbles: true, cancelable: true }));
          return true;
        },
        [params.selector]
      );
      return { hovered: params.selector };
    }

    case "key_press": {
      const { tab } = await resolveTab(params.tabIndex);
      assertScriptableUrl(tab.url || "");
      await ensureDebugger(tab.id);
      const modifiersList = Array.isArray(params.modifiers) ? params.modifiers : [];
      let modMask = 0;
      if (modifiersList.includes("Alt")) modMask |= 1;
      if (modifiersList.includes("Control")) modMask |= 2;
      if (modifiersList.includes("Meta")) modMask |= 4;
      if (modifiersList.includes("Shift")) modMask |= 8;

      const key = String(params.key);
      const code =
        KEY_CODE_MAP[key] || (key.length === 1 ? key.toUpperCase().charCodeAt(0) : 0);

      await chrome.debugger.sendCommand({ tabId: tab.id }, "Input.dispatchKeyEvent", {
        type: key.length === 1 && modMask === 0 ? "keyDown" : "rawKeyDown",
        key,
        text: key.length === 1 && modMask === 0 ? key : undefined,
        modifiers: modMask,
        windowsVirtualKeyCode: code,
        nativeVirtualKeyCode: code
      });
      await chrome.debugger.sendCommand({ tabId: tab.id }, "Input.dispatchKeyEvent", {
        type: "keyUp",
        key,
        modifiers: modMask,
        windowsVirtualKeyCode: code,
        nativeVirtualKeyCode: code
      });
      return { key, modifiers: modifiersList };
    }

    case "fill_form": {
      const { tab } = await resolveTab(params.tabIndex);
      if (params.formSelector) {
        const hasForm = await waitForSelectorInTab(tab.id, params.formSelector, 10000, false);
        if (!hasForm) throw new Error(`Форма не найдена: ${params.formSelector}`);
      }
      await runInTab(
        tab.id,
        (fields) => {
          const setNativeValue = (node, val) => {
            const proto =
              node.tagName === "TEXTAREA"
                ? HTMLTextAreaElement.prototype
                : HTMLInputElement.prototype;
            const desc = Object.getOwnPropertyDescriptor(proto, "value");
            if (desc && desc.set) {
              desc.set.call(node, val);
            } else {
              node.value = val;
            }
          };

          for (const [sel, value] of Object.entries(fields)) {
            const el = document.querySelector(sel);
            if (!el) return { __agError: `Поле не найдено: ${sel}` };
            const tag = el.tagName.toLowerCase();
            const type = (el.type || "").toLowerCase();
            if (tag === "select") {
              el.value = String(value);
              el.dispatchEvent(new Event("change", { bubbles: true }));
            } else if (type === "checkbox" || type === "radio") {
              const targetChecked = Boolean(value);
              if (el.checked !== targetChecked) el.click();
            } else if (el.isContentEditable) {
              el.focus();
              el.textContent = String(value);
              el.dispatchEvent(new InputEvent("input", { bubbles: true, data: String(value) }));
            } else {
              el.focus();
              setNativeValue(el, String(value));
              el.dispatchEvent(new InputEvent("input", { bubbles: true, data: String(value) }));
              el.dispatchEvent(new Event("change", { bubbles: true }));
            }
          }
          return true;
        },
        [params.fields || {}]
      );
      return { filledCount: Object.keys(params.fields || {}).length };
    }

    case "wait_for_element": {
      const { tab } = await resolveTab(params.tabIndex);
      const timeout = typeof params.timeout === "number" ? params.timeout : 30000;
      const visible = params.visible !== false;
      const found = await waitForSelectorInTab(tab.id, params.selector, timeout, visible);
      return { found, selector: params.selector, timeout };
    }

    case "get_page_info": {
      const { tab } = await resolveTab(params.tabIndex);
      assertScriptableUrl(tab.url || "");
      const info = await runInTab(tab.id, () => {
        const metaTags = {};
        document.querySelectorAll("meta").forEach((meta) => {
          const k = meta.getAttribute("name") || meta.getAttribute("property");
          const v = meta.getAttribute("content");
          if (k && v) metaTags[k] = v;
        });
        return {
          url: window.location.href,
          title: document.title,
          description: document.querySelector('meta[name="description"]')?.content || "",
          viewport: document.querySelector('meta[name="viewport"]')?.content || "",
          charset: document.characterSet,
          metaTags
        };
      });
      return info;
    }

    case "screenshot": {
      const { tab } = await resolveTab(params.tabIndex);
      if (!params.fullPage && !params.selector) {
        try {
          await chrome.tabs.update(tab.id, { active: true });
          await new Promise((r) => setTimeout(r, 150));
          const dataUrl = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "png" });
          const base64 = dataUrl.replace(/^data:image\/png;base64,/, "");
          return { data: base64, mimeType: "image/png" };
        } catch {
          // Fallback to CDP Page.captureScreenshot when browser window is minimized or occluded
        }
      }

      assertScriptableUrl(tab.url || "");
      await ensureDebugger(tab.id);
      let clip = undefined;
      if (params.selector) {
        clip = await runInTab(
          tab.id,
          (sel) => {
            const el = document.querySelector(sel);
            if (!el) return { __agError: `Элемент не найден: ${sel}` };
            el.scrollIntoView({ behavior: "instant", block: "center" });
            const r = el.getBoundingClientRect();
            return { x: r.left + window.scrollX, y: r.top + window.scrollY, width: r.width, height: r.height, scale: 1 };
          },
          [params.selector]
        );
      }
      const shot = await chrome.debugger.sendCommand({ tabId: tab.id }, "Page.captureScreenshot", {
        format: "png",
        captureBeyondViewport: !!params.fullPage,
        clip
      });
      return { data: shot.data, mimeType: "image/png" };
    }

    case "evaluate": {
      const { tab } = await resolveTab(params.tabIndex);
      const value = await evaluateWithDebugger(tab.id, String(params.script));
      return { value };
    }

    case "execute_test": {
      const { tab } = await resolveTab(params.tabIndex);
      const selectors = Array.isArray(params.testSelectors) ? params.testSelectors : [];
      for (const sel of selectors) {
        try {
          const ok = await waitForSelectorInTab(tab.id, sel, 5000, true);
          if (ok) {
            await runInTab(tab.id, (s) => document.querySelector(s)?.click(), [sel]);
            await new Promise((r) => setTimeout(r, 400));
          }
        } catch {
          // Continue clicking remaining selectors
        }
      }
      const submitOk = await waitForSelectorInTab(tab.id, params.submitButtonSelector, 10000, true);
      if (!submitOk) throw new Error(`Кнопка отправки не найдена: ${params.submitButtonSelector}`);
      await runInTab(tab.id, (s) => document.querySelector(s)?.click(), [params.submitButtonSelector]);
      return { selectedCount: selectors.length };
    }

    default:
      throw new Error(`Неизвестная команда моста: ${method}`);
  }
}

function sendSocketMessage(payload) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify(payload));
  }
}

async function connectBridge() {
  if (isConnecting) return;
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
    return;
  }

  isConnecting = true;
  try {
    const socket = new WebSocket(BRIDGE_WS_URL);
    ws = socket;

    socket.onopen = async () => {
      isConnecting = false;
      lastError = "";
      updateBadge(true);
      const tabs = await chrome.tabs.query({}).catch(() => []);
      sendSocketMessage({
        type: "hello",
        browser: "YandexBrowser",
        tabCount: tabs.length
      });
    };

    socket.onmessage = async (event) => {
      let msg;
      try {
        msg = JSON.parse(String(event.data));
      } catch {
        return;
      }

      if (msg.type === "welcome" || msg.type === "pong") {
        return;
      }

      if (msg.id && msg.method) {
        try {
          const result = await handleRpcMethod(msg.method, msg.params || {});
          sendSocketMessage({ id: msg.id, ok: true, result });
        } catch (err) {
          sendSocketMessage({
            id: msg.id,
            ok: false,
            error: String(err?.message || err || "Extension execution failed")
          });
        }
      }
    };

    socket.onerror = () => {
      isConnecting = false;
      lastError = "WS недоступен, включаем HTTP-резерв";
      startHttpPollFallback();
    };

    socket.onclose = () => {
      isConnecting = false;
      if (ws === socket) {
        ws = null;
      }
      if (!httpPollActive) {
        updateBadge(false);
      }
      if (!reconnectTimer) {
        reconnectTimer = setTimeout(() => {
          reconnectTimer = null;
          connectBridge();
        }, 3000);
      }
    };
  } catch (err) {
    isConnecting = false;
    lastError = String(err?.message || err);
    updateBadge(false);
    startHttpPollFallback();
  }
}

async function startHttpPollFallback() {
  if (httpPollActive) return;
  httpPollActive = true;
  try {
    while (httpPollActive && (!ws || ws.readyState !== WebSocket.OPEN)) {
      try {
        const tabs = await chrome.tabs.query({}).catch(() => []);
        const res = await fetch(`${BRIDGE_HTTP_BASE}/poll?tabCount=${tabs.length}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        updateBadge(true);
        lastError = "";
        const data = await res.json();
        const cmd = data?.command;
        if (cmd && cmd.id && cmd.method) {
          let payload;
          try {
            const result = await handleRpcMethod(cmd.method, cmd.params || {});
            payload = { id: cmd.id, ok: true, result };
          } catch (err) {
            payload = {
              id: cmd.id,
              ok: false,
              error: String(err?.message || err || "Extension execution failed")
            };
          }
          await fetch(`${BRIDGE_HTTP_BASE}/reply`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
          });
        }
      } catch (err) {
        updateBadge(false);
        lastError = "Мост 127.0.0.1:9333 не запущен";
        await new Promise((r) => setTimeout(r, 2500));
      }
    }
  } finally {
    httpPollActive = false;
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg?.type === "get_status") {
    chrome.tabs.query({}).then((tabs) => {
      sendResponse({
        status: connectionStatus,
        bridgeUrl: BRIDGE_WS_URL,
        tabCount: tabs.length,
        lastError
      });
    });
    return true;
  }
  if (msg?.type === "reconnect") {
    try {
      if (ws) ws.close();
    } catch {}
    ws = null;
    httpPollActive = false;
    connectBridge().then(() => sendResponse({ ok: true }));
    return true;
  }
  return false;
});

try {
  chrome.alarms.create(KEEPALIVE_ALARM, { periodInMinutes: 0.5 });
} catch {
  // Ignore alarm creation issues on older browsers
}
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === KEEPALIVE_ALARM) {
    if ((!ws || ws.readyState !== WebSocket.OPEN) && !httpPollActive) {
      connectBridge();
    } else if (ws && ws.readyState === WebSocket.OPEN) {
      sendSocketMessage({ type: "ping", ts: Date.now() });
    }
  }
});

chrome.runtime.onStartup.addListener(connectBridge);
chrome.runtime.onInstalled.addListener(connectBridge);
updateBadge(false);
connectBridge();
