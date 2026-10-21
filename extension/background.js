/**
 * Streaming relay between the in-page panel and the local FastAPI server.
 *
 * The canvas page is HTTPS and the LangGraph server is plain HTTP on
 * loopback, so the fetch happens here (extension origin + host permissions)
 * rather than in the content script, where the browser would block it.
 */

// Keep serverUrl in step with FIELDS in options.js: set both to the deployed
// server's HTTPS URL before packaging the extension for users.
const DEFAULTS = { serverUrl: "http://127.0.0.1:8000", accessToken: "" };

async function getSettings() {
  return { ...DEFAULTS, ...(await chrome.storage.sync.get(DEFAULTS)) };
}

chrome.action.onClicked.addListener(async (tab) => {
  if (!tab.id) return;
  try {
    await chrome.tabs.sendMessage(tab.id, { type: "toggle-panel" });
  } catch {
    // No content script on this page (wrong domain) — nothing to toggle.
  }
});

chrome.runtime.onConnect.addListener((port) => {
  if (port.name !== "aba-chat") return;
  let controller = null;

  port.onMessage.addListener(async (msg) => {
    if (msg.type === "ping") return; // keeps this worker alive between LLM hops
    if (msg.type === "abort") {
      controller?.abort();
      return;
    }
    if (msg.type !== "send") return;

    controller = new AbortController();
    try {
      const settings = await getSettings();
      const res = await startRequest(settings, msg, controller.signal);
      if (!res.ok) throw new Error(httpError(res));
      await pump(res, (event) => port.postMessage(event));
    } catch (err) {
      if (err.name !== "AbortError") {
        port.postMessage({ type: "error", message: describe(err) });
      }
    }
    try {
      port.postMessage({ type: "done" });
    } catch {
      // panel already closed
    }
  });

  port.onDisconnect.addListener(() => controller?.abort());
});

function authHeaders({ accessToken }) {
  return accessToken ? { Authorization: `Bearer ${accessToken}` } : {};
}

function httpError(res) {
  if (res.status === 401) {
    return "Access token missing or invalid. Paste the token you were given into the extension options.";
  }
  return `server returned ${res.status} ${res.statusText}`;
}

function startRequest(settings, msg, signal) {
  const serverUrl = settings.serverUrl.replace(/\/$/, "");
  const { message, threadId, mode, files } = msg;

  if (files && files.length) {
    const form = new FormData();
    form.append("thread_id", threadId);
    form.append("message", message);
    form.append("mode", mode);
    for (const file of files) {
      form.append("files", base64ToBlob(file.b64, file.type), file.name);
    }
    return fetch(`${serverUrl}/api/upload`, {
      method: "POST",
      headers: authHeaders(settings),
      body: form,
      signal,
    });
  }

  return fetch(`${serverUrl}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders(settings) },
    body: JSON.stringify({ message, thread_id: threadId, mode }),
    signal,
  });
}

async function pump(res, emit) {
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop();
    for (const part of parts) {
      const line = part.split("\n").find((l) => l.startsWith("data: "));
      if (!line) continue;
      try {
        emit(JSON.parse(line.slice(6)));
      } catch {
        // ignore a partial/!JSON frame rather than killing the stream
      }
    }
  }
}

function base64ToBlob(b64, type) {
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  return new Blob([bytes], { type: type || "application/octet-stream" });
}

function describe(err) {
  const text = String(err?.message || err);
  if (text.includes("Failed to fetch")) {
    return "Cannot reach the assistant server. Is uvicorn running on the URL set in the extension options?";
  }
  return text;
}

chrome.runtime.onMessage.addListener((msg, _sender, respond) => {
  if (msg.type === "history") {
    // Replays the saved thread so the panel can restore the chat after a page
    // reload (e.g. the refresh that follows "Insert into canvas").
    getSettings()
      .then(async (settings) => {
        const url = `${settings.serverUrl.replace(/\/$/, "")}/api/history?thread_id=${encodeURIComponent(msg.threadId)}`;
        const res = await fetch(url, { headers: authHeaders(settings) });
        if (!res.ok) throw new Error(httpError(res));
        return res.json();
      })
      .then((data) => respond({ ok: true, messages: data.messages }))
      .catch((err) => respond({ ok: false, error: describe(err) }));
    return true;
  }
  if (msg.type !== "health") return;
  getSettings()
    .then(({ serverUrl }) => fetch(`${serverUrl.replace(/\/$/, "")}/api/health`))
    .then((r) => r.json())
    .then((data) => respond({ ok: true, ...data }))
    .catch((err) => respond({ ok: false, error: describe(err) }));
  return true; // respond asynchronously
});
