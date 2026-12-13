async function refreshStatus() {
  const pill = document.getElementById("statusPill");
  const meta = document.getElementById("meta");
  try {
    const res = await chrome.runtime.sendMessage({ type: "get_status" });
    const connected = res?.status === "connected";
    pill.textContent = connected ? "Подключено к Antigravity" : "Ожидание моста";
    pill.className = "pill " + (connected ? "on" : "off");
    meta.textContent = `Вкладок: ${res?.tabCount ?? 0} | Адрес: ${res?.bridgeUrl || "ws://127.0.0.1:9333/extension"}${res?.lastError && !connected ? "\n" + res.lastError : ""}`;
  } catch (err) {
    pill.textContent = "Ошибка статуса";
    pill.className = "pill off";
    meta.textContent = String(err?.message || err);
  }
}

document.getElementById("reconnectBtn").addEventListener("click", async () => {
  await chrome.runtime.sendMessage({ type: "reconnect" });
  setTimeout(refreshStatus, 400);
});

refreshStatus();
