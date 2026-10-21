const FIELDS = {
  serverUrl: "http://127.0.0.1:8000",
  accessToken: "",
  platformApiBase: "",
  apiKey: "",
};

chrome.storage.sync.get(FIELDS).then((saved) => {
  for (const key of Object.keys(FIELDS)) {
    document.getElementById(key).value = saved[key];
  }
});

document.getElementById("save").onclick = async () => {
  const values = {};
  for (const key of Object.keys(FIELDS)) {
    values[key] = document.getElementById(key).value.trim();
  }
  values.serverUrl = values.serverUrl || FIELDS.serverUrl;
  await chrome.storage.sync.set(values);

  const saved = document.getElementById("saved");
  saved.textContent = "Saved";
  setTimeout(() => (saved.textContent = ""), 1500);
};
