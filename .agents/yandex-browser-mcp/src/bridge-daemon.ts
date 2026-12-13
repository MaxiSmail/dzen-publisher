import http from "node:http";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { WebSocketServer, WebSocket } from "ws";

export const DEFAULT_BRIDGE_PORT = Number(process.env.YANDEX_BRIDGE_PORT || 9333);

interface PendingCall {
  resolve: (value: unknown) => void;
  reject: (reason: Error) => void;
  timer: NodeJS.Timeout;
}

interface QueuedCommand {
  id: string;
  method: string;
  params: Record<string, unknown>;
}

interface ExtensionResponse {
  id?: string;
  type?: string;
  ok?: boolean;
  result?: unknown;
  error?: string;
  browser?: string;
  tabCount?: number;
}

export interface BridgeHandle {
  server: http.Server;
  wss: WebSocketServer;
  port: number;
  close: () => Promise<void>;
}

function readJsonBody(req: http.IncomingMessage): Promise<Record<string, unknown>> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    let totalBytes = 0;
    req.on("data", (chunk: Buffer) => {
      totalBytes += chunk.length;
      if (totalBytes > 5 * 1024 * 1024) {
        reject(new Error("Payload too large"));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      try {
        const raw = Buffer.concat(chunks).toString("utf8").trim();
        resolve(raw ? (JSON.parse(raw) as Record<string, unknown>) : {});
      } catch {
        reject(new Error("Invalid JSON payload"));
      }
    });
    req.on("error", reject);
  });
}

function sendJson(res: http.ServerResponse, status: number, payload: unknown): void {
  const body = JSON.stringify(payload);
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": Buffer.byteLength(body),
    "Access-Control-Allow-Origin": "*"
  });
  res.end(body);
}

/**
 * Starts the localhost-only HTTP + WebSocket bridge supporting both WS and HTTP long-polling.
 */
export async function startBridgeServer(port = DEFAULT_BRIDGE_PORT): Promise<BridgeHandle> {
  const startedAt = Date.now();
  let activeExtensionSocket: WebSocket | null = null;
  let lastHttpPollAt = 0;
  let activePollWaiter: {
    res: http.ServerResponse;
    timer: NodeJS.Timeout;
  } | null = null;
  const httpCommandQueue: QueuedCommand[] = [];
  let extensionMeta: { browser?: string; tabCount?: number; connectedAt?: string; transport?: string } = {};
  const pending = new Map<string, PendingCall>();

  const isHttpExtActive = () =>
    !!activePollWaiter || Date.now() - lastHttpPollAt < 45000;

  const isExtensionConnected = () =>
    (!!activeExtensionSocket && activeExtensionSocket.readyState === WebSocket.OPEN) ||
    isHttpExtActive();

  const settleRpc = (msg: ExtensionResponse) => {
    if (!msg.id || !pending.has(msg.id)) return;
    const entry = pending.get(msg.id)!;
    pending.delete(msg.id);
    clearTimeout(entry.timer);
    if (msg.ok) {
      entry.resolve(msg.result);
    } else {
      entry.reject(new Error(msg.error || "Unknown extension execution error"));
    }
  };

  const rejectAllPending = (reason: string) => {
    for (const [id, entry] of pending.entries()) {
      clearTimeout(entry.timer);
      entry.reject(new Error(reason));
      pending.delete(id);
    }
  };

  const flushHttpWaiter = () => {
    if (activePollWaiter && httpCommandQueue.length > 0) {
      const waiter = activePollWaiter;
      activePollWaiter = null;
      clearTimeout(waiter.timer);
      const cmd = httpCommandQueue.shift()!;
      sendJson(waiter.res, 200, { command: cmd });
    }
  };

  const server = http.createServer(async (req, res) => {
    const reqUrl = new URL(req.url || "/", "http://127.0.0.1");
    const pathname = reqUrl.pathname;

    if (req.method === "OPTIONS") {
      res.writeHead(204, {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type"
      });
      res.end();
      return;
    }

    if (req.method === "GET" && pathname === "/health") {
      sendJson(res, 200, {
        ok: true,
        extensionConnected: isExtensionConnected(),
        pendingCalls: pending.size,
        uptimeMs: Date.now() - startedAt,
        extensionMeta
      });
      return;
    }

    // HTTP long-poll transport fallback for environments where MV3 WebSocket is blocked
    if (req.method === "GET" && pathname === "/poll") {
      lastHttpPollAt = Date.now();
      const tabCountParam = reqUrl.searchParams.get("tabCount");
      extensionMeta = {
        ...extensionMeta,
        browser: "YandexBrowser",
        transport: "http-poll",
        connectedAt: extensionMeta.connectedAt || new Date().toISOString(),
        tabCount: tabCountParam ? Number(tabCountParam) : extensionMeta.tabCount
      };

      if (httpCommandQueue.length > 0) {
        const cmd = httpCommandQueue.shift()!;
        sendJson(res, 200, { command: cmd });
        return;
      }

      if (activePollWaiter) {
        clearTimeout(activePollWaiter.timer);
        try {
          sendJson(activePollWaiter.res, 200, { command: null });
        } catch {
          // ignore stale closed poll
        }
        activePollWaiter = null;
      }

      const timer = setTimeout(() => {
        if (activePollWaiter?.res === res) {
          activePollWaiter = null;
          sendJson(res, 200, { command: null });
        }
      }, 20000);

      activePollWaiter = { res, timer };
      req.on("close", () => {
        if (activePollWaiter?.res === res) {
          clearTimeout(activePollWaiter.timer);
          activePollWaiter = null;
        }
      });
      return;
    }

    if (req.method === "POST" && pathname === "/reply") {
      lastHttpPollAt = Date.now();
      try {
        const body = (await readJsonBody(req)) as ExtensionResponse;
        settleRpc(body);
        sendJson(res, 200, { ok: true });
      } catch (err) {
        sendJson(res, 400, { ok: false, error: (err as Error).message });
      }
      return;
    }

    if (req.method === "POST" && pathname === "/rpc") {
      if (!isExtensionConnected()) {
        sendJson(res, 503, {
          ok: false,
          error:
            "Расширение Яндекс Браузера не подключено к локальному мосту. Откройте browser://extensions, включите «Режим разработчика» и загрузите папку .agents/yandex-browser-mcp/extension."
        });
        return;
      }

      let body: Record<string, unknown>;
      try {
        body = await readJsonBody(req);
      } catch (err) {
        sendJson(res, 400, { ok: false, error: (err as Error).message });
        return;
      }

      const method = typeof body.method === "string" ? body.method : "";
      if (!method) {
        sendJson(res, 400, { ok: false, error: "Missing RPC method" });
        return;
      }

      const params =
        body.params && typeof body.params === "object" ? (body.params as Record<string, unknown>) : {};
      const timeoutMs =
        typeof body.timeoutMs === "number" && body.timeoutMs > 0
          ? Math.min(body.timeoutMs, 120000)
          : 35000;

      const id = crypto.randomUUID();
      try {
        const result = await new Promise<unknown>((resolve, reject) => {
          const timer = setTimeout(() => {
            pending.delete(id);
            reject(new Error(`RPC timeout (${timeoutMs}ms) for method ${method}`));
          }, timeoutMs);

          pending.set(id, { resolve, reject, timer });

          if (activeExtensionSocket && activeExtensionSocket.readyState === WebSocket.OPEN) {
            activeExtensionSocket.send(JSON.stringify({ id, method, params }), (err) => {
              if (err) {
                clearTimeout(timer);
                pending.delete(id);
                reject(err);
              }
            });
          } else {
            httpCommandQueue.push({ id, method, params });
            flushHttpWaiter();
          }
        });

        sendJson(res, 200, { ok: true, result });
      } catch (err) {
        const message = (err as Error).message;
        const status = message.includes("timeout") ? 504 : 502;
        sendJson(res, status, { ok: false, error: message });
      }
      return;
    }

    sendJson(res, 404, { ok: false, error: "Not found" });
  });

  const wss = new WebSocketServer({ server, path: "/extension" });

  wss.on("connection", (ws, req) => {
    console.error(`[yandex-bridge] Extension WS connected from ${req.headers.origin || "unknown"}`);
    if (activeExtensionSocket && activeExtensionSocket !== ws) {
      try {
        activeExtensionSocket.close(1000, "Replaced by newer extension connection");
      } catch {
        // Ignore stale socket close errors
      }
      rejectAllPending("Extension reconnected");
    }

    activeExtensionSocket = ws;
    extensionMeta = { connectedAt: new Date().toISOString(), transport: "websocket" };

    ws.on("message", (raw: Buffer | string) => {
      let msg: ExtensionResponse;
      try {
        msg = JSON.parse(typeof raw === "string" ? raw : raw.toString("utf8")) as ExtensionResponse;
      } catch {
        return;
      }

      if (msg.type === "ping") {
        if (ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ type: "pong", ts: Date.now() }));
        }
        return;
      }

      if (msg.type === "hello") {
        extensionMeta = {
          ...extensionMeta,
          browser: msg.browser || "YandexBrowser",
          tabCount: typeof msg.tabCount === "number" ? msg.tabCount : undefined
        };
        if (ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ type: "welcome", ts: Date.now() }));
        }
        return;
      }

      settleRpc(msg);
    });

    ws.on("close", () => {
      console.error("[yandex-bridge] Extension WS disconnected");
      if (activeExtensionSocket === ws) {
        activeExtensionSocket = null;
        rejectAllPending("Extension disconnected");
      }
    });

    ws.on("error", () => {
      if (activeExtensionSocket === ws) {
        activeExtensionSocket = null;
        rejectAllPending("Extension socket error");
      }
    });
  });

  await new Promise<void>((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, "127.0.0.1", () => {
      server.removeListener("error", reject);
      resolve();
    });
  });

  const addr = server.address();
  const boundPort = typeof addr === "object" && addr ? addr.port : port;

  const close = async () => {
    if (activePollWaiter) {
      clearTimeout(activePollWaiter.timer);
      try {
        activePollWaiter.res.end();
      } catch {
        // ignore
      }
      activePollWaiter = null;
    }
    rejectAllPending("Bridge server shutting down");
    for (const client of (wss as unknown as { clients?: Set<WebSocket> }).clients || []) {
      try {
        client.terminate();
      } catch {
        // ignore
      }
    }
    await new Promise<void>((resolve) => wss.close(() => resolve()));
    await new Promise<void>((resolve) => server.close(() => resolve()));
  };

  return { server, wss, port: boundPort, close };
}

function isDirectExecution(): boolean {
  if (!process.argv[1]) return false;
  const selfPath = fs.realpathSync(fileURLToPath(import.meta.url));
  const argPath = fs.realpathSync(path.resolve(process.argv[1]));
  return process.platform === "win32"
    ? selfPath.toLowerCase() === argPath.toLowerCase()
    : selfPath === argPath;
}

if (isDirectExecution()) {
  startBridgeServer(DEFAULT_BRIDGE_PORT)
    .then((handle) => {
      console.error(`[yandex-bridge] Listening on http://127.0.0.1:${handle.port}`);
      const shutdown = async () => {
        await handle.close();
        process.exit(0);
      };
      process.on("SIGINT", shutdown);
      process.on("SIGTERM", shutdown);
    })
    .catch((err) => {
      console.error("[yandex-bridge] Failed to start:", err);
      process.exit(1);
    });
}
