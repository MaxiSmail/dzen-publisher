import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { WebSocket } from "ws";
import { startBridgeServer } from "../build/bridge-daemon.js";
import { getBridgeHealth, callExtensionRpc } from "../build/bridge-client.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, "..");

test("manifest.json and extension scripts are valid", () => {
  const manifestPath = path.join(rootDir, "extension", "manifest.json");
  const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
  assert.equal(manifest.manifest_version, 3);
  assert.ok(manifest.permissions.includes("tabs"));
  assert.ok(manifest.permissions.includes("scripting"));
  assert.ok(manifest.permissions.includes("debugger"));
  assert.equal(manifest.background.service_worker, "background.js");
  assert.ok(fs.existsSync(path.join(rootDir, "extension", "background.js")));
  assert.ok(fs.existsSync(path.join(rootDir, "extension", "popup.html")));
  assert.ok(fs.existsSync(path.join(rootDir, "extension", "popup.js")));
});

test("bridge daemon handles health, WS handshake, RPC round-trip, errors, and timeouts", async () => {
  const bridge = await startBridgeServer(0);
  const { port } = bridge;

  try {
    const initialHealth = await getBridgeHealth(port);
    assert.equal(initialHealth?.ok, true);
    assert.equal(initialHealth?.extensionConnected, false);

    // RPC without extension returns error
    await assert.rejects(
      () => callExtensionRpc("list_tabs", {}, 1000, port),
      /не подключено/i
    );

    const ws = new WebSocket(`ws://127.0.0.1:${port}/extension`);
    await new Promise((resolve, reject) => {
      ws.once("open", resolve);
      ws.once("error", reject);
    });

    ws.send(JSON.stringify({ type: "hello", browser: "YandexBrowser", tabCount: 3 }));
    await new Promise((r) => setTimeout(r, 80));

    const connectedHealth = await getBridgeHealth(port);
    assert.equal(connectedHealth?.extensionConnected, true);
    assert.equal(connectedHealth?.extensionMeta?.tabCount, 3);

    ws.on("message", (raw) => {
      const msg = JSON.parse(raw.toString());
      if (msg.method === "list_tabs") {
        ws.send(
          JSON.stringify({
            id: msg.id,
            ok: true,
            result: {
              tabs: [{ index: 0, id: 101, title: "VK", url: "https://vk.com", active: true }]
            }
          })
        );
      } else if (msg.method === "fail_me") {
        ws.send(
          JSON.stringify({
            id: msg.id,
            ok: false,
            error: "Simulated tab failure"
          })
        );
      } else if (msg.method === "hang_me") {
        // intentionally do not respond to test timeout
      }
    });

    const tabsRes = await callExtensionRpc("list_tabs", {}, 2000, port);
    assert.equal(tabsRes.tabs.length, 1);
    assert.equal(tabsRes.tabs[0].url, "https://vk.com");

    await assert.rejects(
      () => callExtensionRpc("fail_me", {}, 2000, port),
      /Simulated tab failure/
    );

    await assert.rejects(
      () => callExtensionRpc("hang_me", {}, 250, port),
      /RPC timeout/
    );

    ws.close();
    await new Promise((r) => setTimeout(r, 80));

    // HTTP long-poll transport fallback test
    const pollPromise = fetch(`http://127.0.0.1:${port}/poll?tabCount=2`).then((r) => r.json());
    await new Promise((r) => setTimeout(r, 40));
    const healthPoll = await getBridgeHealth(port);
    assert.equal(healthPoll?.extensionConnected, true);

    const rpcPromise = callExtensionRpc("get_page_info", { tabIndex: 0 }, 2000, port);
    const polled = await pollPromise;
    assert.equal(polled.command.method, "get_page_info");

    const replyRes = await fetch(`http://127.0.0.1:${port}/reply`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: polled.command.id, ok: true, result: { title: "Dzen" } })
    });
    assert.equal(replyRes.status, 200);
    const rpcResult = await rpcPromise;
    assert.equal(rpcResult.title, "Dzen");
  } finally {
    await bridge.close();
  }
});
