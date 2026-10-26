/**
 * Streaming relay between the in-page panel and the local FastAPI server.
 *
 * The canvas page is HTTPS and the LangGraph server is plain HTTP on
 * loopback, so the fetch happens here (extension origin + host permissions)
 * rather than in the content script, where the browser would block it.
 */

// Keep serverUrl in step with FIELDS in options.js: set both to the deployed
// server's HTTPS URL before packaging the extension for users.
const DEFAULTS = { serverUrl: "http://127.0.0.1:8000" };
// Credentials live in storage.local only: storage.sync would copy them to the
// user's browser account and every browser signed into it.
const SECRETS = { accessToken: "", dalilaSession: "" };

async function getSettings() {
  await moveSecretsOffSync();
  return {
    ...DEFAULTS,
    ...(await chrome.storage.sync.get(DEFAULTS)),
    ...(await chrome.storage.local.get(SECRETS)),
  };
}

// Earlier versions kept the access token (and platform key) in storage.sync.
async function moveSecretsOffSync() {
  const old = await chrome.storage.sync.get({ accessToken: "", apiKey: "" });
  const moved = Object.fromEntries(Object.entries(old).filter(([, v]) => v));
  if (Object.keys(moved).length) await chrome.storage.local.set(moved);
  await chrome.storage.sync.remove(["accessToken", "apiKey"]);
}

// Plain http only to this machine; anything else must be https, or the
// conversation and the session secret would cross the network in clear text.
function serverBase(settings) {
  const url = new URL(settings.serverUrl);
  const loopback = ["127.0.0.1", "localhost", "[::1]"].includes(url.hostname);
  if (url.protocol !== "https:" && !(url.protocol === "http:" && loopback)) {
    throw new Error("The server URL must start with https:// (http is only allowed for 127.0.0.1/localhost).");
  }
  return url.origin + url.pathname.replace(/\/$/, "");
}

// The anonymous session that owns this browser's conversations. Created once,
// kept in storage.local, sent with every request. Clearing extension data
// starts a new session (old conversations stay unreachable).
async function sessionHeaders(settings, renew = false) {
  let session = renew ? "" : settings.dalilaSession;
  if (!session) {
    const res = await fetch(`${serverBase(settings)}/api/session`, {
      method: "POST",
      headers: authHeaders(settings),
    });
    if (!res.ok) throw new Error(httpError(res));
    session = (await res.json()).session;
    await chrome.storage.local.set({ dalilaSession: session });
    settings.dalilaSession = session;
  }
  return { ...authHeaders(settings), "X-Dalila-Session": session };
}

// fetch with the session; a session the server no longer accepts (pepper
// rotated) is replaced once.
async function sessionFetch(settings, path, init = {}) {
  const go = async (renew) =>
    fetch(`${serverBase(settings)}${path}`, {
      ...init,
      headers: { ...(init.headers || {}), ...(await sessionHeaders(settings, renew)) },
    });
  let res = await go(false);
  if (res.status === 401 && (await res.clone().text()).includes("session_required")) {
    res = await go(true);
  }
  return res;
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
  if (res.status === 429) return "Too many requests: wait a minute and try again.";
  if (res.status === 413) return "Attachment too large (5 MB per file, 10 files at most).";
  return `server returned ${res.status} ${res.statusText}`;
}

function startRequest(settings, msg, signal) {
  const { message, threadId, mode, files, platform } = msg;

  if (files && files.length) {
    const form = new FormData();
    form.append("thread_id", threadId);
    form.append("message", message);
    form.append("mode", mode);
    form.append("platform", platform || "");
    for (const file of files) {
      form.append("files", base64ToBlob(file.b64, file.type), file.name);
    }
    return sessionFetch(settings, "/api/upload", { method: "POST", body: form, signal });
  }

  return sessionFetch(settings, "/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, thread_id: threadId, mode, platform: platform || null }),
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
        const res = await sessionFetch(settings, `/api/history?thread_id=${encodeURIComponent(msg.threadId)}`);
        if (!res.ok) throw new Error(httpError(res));
        return res.json();
      })
      .then((data) => respond({ ok: true, messages: data.messages }))
      .catch((err) => respond({ ok: false, error: describe(err) }));
    return true;
  }
  if (msg.type === "forget") {
    // "New conversation" erases the previous one on the server: the panel can
    // never reopen it, so keeping it would only keep data around.
    getSettings()
      .then((settings) => sessionFetch(settings, `/api/history?thread_id=${encodeURIComponent(msg.threadId)}`,
        { method: "DELETE" }))
      .then((res) => respond({ ok: res.ok }))
      .catch((err) => respond({ ok: false, error: describe(err) }));
    return true;
  }
  if (msg.type !== "health") return;
  getSettings()
    .then((settings) => fetch(`${serverBase(settings)}/api/health`))
    .then((r) => r.json())
    .then((data) => respond({ ok: true, ...data }))
    .catch((err) => respond({ ok: false, error: describe(err) }));
  return true; // respond asynchronously
});
