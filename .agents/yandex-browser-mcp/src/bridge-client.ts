import fs from "node:fs";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

export const DEFAULT_BRIDGE_PORT = Number(process.env.YANDEX_BRIDGE_PORT || 9333);

export interface BridgeHealth {
  ok: boolean;
  extensionConnected: boolean;
  pendingCalls?: number;
  uptimeMs?: number;
  extensionMeta?: {
    browser?: string;
    tabCount?: number;
    connectedAt?: string;
  };
}

/**
 * Fetches health status from the local Yandex extension bridge server.
 */
export async function getBridgeHealth(port = DEFAULT_BRIDGE_PORT): Promise<BridgeHealth | null> {
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 1200);
    const res = await fetch(`http://127.0.0.1:${port}/health`, {
      signal: controller.signal
    });
    clearTimeout(timer);
    if (!res.ok) return null;
    return (await res.json()) as BridgeHealth;
  } catch {
    return null;
  }
}

/**
 * Ensures the detached single-instance local bridge daemon is running on 127.0.0.1:port.
 */
export async function ensureBridgeRunning(port = DEFAULT_BRIDGE_PORT): Promise<BridgeHealth | null> {
  const existing = await getBridgeHealth(port);
  if (existing?.ok) return existing;

  const currentDir = path.dirname(fileURLToPath(import.meta.url));
  const daemonJs = path.join(currentDir, "bridge-daemon.js");
  if (!fs.existsSync(daemonJs)) {
    throw new Error(`Не найден файл моста: ${daemonJs}`);
  }

  const child = spawn(process.execPath, [daemonJs], {
    detached: true,
    stdio: "ignore",
    windowsHide: true,
    env: {
      ...process.env,
      YANDEX_BRIDGE_PORT: String(port)
    }
  });
  child.unref();

  for (let i = 0; i < 15; i++) {
    await new Promise((r) => setTimeout(r, 200));
    const health = await getBridgeHealth(port);
    if (health?.ok) return health;
  }

  return null;
}

/**
 * Invokes an action on the connected Yandex Browser extension via the local bridge.
 */
export async function callExtensionRpc<T = unknown>(
  method: string,
  params: Record<string, unknown> = {},
  timeoutMs = 35000,
  port = DEFAULT_BRIDGE_PORT
): Promise<T> {
  await ensureBridgeRunning(port);

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs + 2000);
  try {
    const res = await fetch(`http://127.0.0.1:${port}/rpc`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ method, params, timeoutMs }),
      signal: controller.signal
    });

    const data = (await res.json()) as { ok?: boolean; result?: T; error?: string };
    if (!res.ok || !data.ok) {
      throw new Error(data.error || `Extension RPC failed with HTTP ${res.status}`);
    }
    return data.result as T;
  } finally {
    clearTimeout(timer);
  }
}
