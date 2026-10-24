const FIELDS = {
  serverUrl: "http://127.0.0.1:8000",
  accessToken: "",
  platformApiBase: "",
  apiKey: "",
};
// Credentials stay on this device (storage.local); storage.sync would copy them
// to the browser account.
const LOCAL = new Set(["accessToken", "apiKey"]);

async function load() {
  const synced = await chrome.storage.sync.get(FIELDS);
  const local = await chrome.storage.local.get({ accessToken: synced.accessToken, apiKey: synced.apiKey });
  for (const key of Object.keys(FIELDS)) {
    document.getElementById(key).value = LOCAL.has(key) ? local[key] : synced[key];
  }
}

function validServerUrl(value) {
  try {
    const url = new URL(value);
    const loopback = ["127.0.0.1", "localhost", "[::1]"].includes(url.hostname);
    return url.protocol === "https:" || (url.protocol === "http:" && loopback);
  } catch {
    return false;
  }
}

load();

document.getElementById("save").onclick = async () => {
  const values = {};
  for (const key of Object.keys(FIELDS)) {
    values[key] = document.getElementById(key).value.trim();
  }
  values.serverUrl = values.serverUrl || FIELDS.serverUrl;
  const saved = document.getElementById("saved");
  if (!validServerUrl(values.serverUrl)) {
    saved.textContent = "Server URL must be https:// (http only for 127.0.0.1/localhost)";
    return;
  }
  const local = Object.fromEntries(Object.entries(values).filter(([k]) => LOCAL.has(k)));
  const synced = Object.fromEntries(Object.entries(values).filter(([k]) => !LOCAL.has(k)));
  // A new server or token means a new session there.
  const before = await chrome.storage.sync.get({ serverUrl: FIELDS.serverUrl });
  if (before.serverUrl !== values.serverUrl) local.dalilaSession = "";
  await chrome.storage.local.set(local);
  await chrome.storage.sync.set(synced);
  await chrome.storage.sync.remove([...LOCAL]);

  saved.textContent = "Saved";
  setTimeout(() => (saved.textContent = ""), 1500);
};
