/**
 * In-page chat panel for the ABA Fusion canvas.
 *
 * Talks to the LangGraph server through the background worker and inserts a
 * finished flow into the platform by creating it through the platform's own
 * API, using the session the user is already logged in with.
 */

(() => {
  if (window.__abaFlowAssistantLoaded) return;
  window.__abaFlowAssistantLoaded = true;

  const MODES = [
    { value: "auto", label: "Auto", hint: "Let the supervisor pick" },
    { value: "simple", label: "Simple Q&A", hint: "Answers only, never builds" },
    { value: "full", label: "Build Flow", hint: "Always run the full pipeline" },
  ];
  const MAX_FILE_BYTES = 5 * 1024 * 1024;
  const ACCEPT = ".txt,.md,.markdown,.json,.yaml,.yml,.csv,.log,.pdf,.docx";

  let threadId = crypto.randomUUID();
  let mode = "auto";
  let pendingFiles = [];
  let busy = false;

  // ---------------------------------------------------------------- shell ---
  const host = document.createElement("div");
  host.id = "aba-flow-assistant-host";
  const shadow = host.attachShadow({ mode: "open" });
  document.documentElement.appendChild(host);

  fetch(chrome.runtime.getURL("panel.css"))
    .then((r) => r.text())
    .then((css) => {
      const style = document.createElement("style");
      style.textContent = css;
      shadow.prepend(style);
    });

  const root = document.createElement("div");
  root.className = "widget";
  root.innerHTML = `
    <div class="panel">
      <header>
        <span class="dot" id="dot"></span>
        <h1>Dalida AI</h1>
        <span class="status" id="status">connecting…</span>
        <span class="spacer"></span>
        <button class="icon" id="newThread" title="Start a new conversation">&#8635;</button>
        <button class="icon" id="hide" title="Minimise">&#10005;</button>
      </header>
      <div class="log" id="log"></div>
      <div class="composer">
        <div class="chips" id="chips"></div>
        <textarea id="input" rows="1"
          placeholder="Ask a question, or describe the flow to build…"></textarea>
        <div class="bar">
          <button class="pill" id="attach" title="Attach a spec or documentation file">+</button>
          <div class="modewrap" id="modeWrap">
            <button class="pill mode" id="modeBtn">
              <span class="bolt">&#9889;</span><span id="modeLabel">Auto</span><span class="caret">&#9662;</span>
            </button>
            <div class="menu" id="modeMenu" hidden></div>
          </div>
          <span class="spacer"></span>
          <button class="send" id="send" title="Send">&#8593;</button>
        </div>
      </div>
    </div>
    <button class="launcher" id="launcher" title="Dalida AI">
      <svg class="ic ic-chat" viewBox="0 0 24 24" width="22" height="22" fill="currentColor"><path d="M12 3c-5 0-9 3.3-9 7.4 0 2.3 1.2 4.3 3.1 5.7-.1 1-.6 2.3-1.6 3.4 1.8-.2 3.4-.9 4.6-1.8.9.2 1.9.3 2.9.3 5 0 9-3.3 9-7.6C21 6.3 17 3 12 3z"/></svg>
      <svg class="ic ic-close" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg>
    </button>
    <input type="file" id="file" multiple hidden accept="${ACCEPT}">
  `;
  shadow.appendChild(root);

  const $ = (id) => shadow.getElementById(id);
  const log = $("log");
  const input = $("input");
  const chips = $("chips");
  const modeMenu = $("modeMenu");
  const modeLabel = $("modeLabel");
  const statusEl = $("status");
  const dot = $("dot");

  // ----------------------------------------------------------- mode pills ---
  for (const option of MODES) {
    const item = document.createElement("button");
    item.className = "menu-item";
    item.dataset.value = option.value;
    item.innerHTML = `<b>${option.label}</b><small>${option.hint}</small>`;
    item.onclick = () => {
      mode = option.value;
      modeLabel.textContent = option.label;
      chrome.storage.sync.set({ mode });
      renderMenu();
      modeMenu.hidden = true;
    };
    modeMenu.appendChild(item);
  }

  function renderMenu() {
    for (const item of modeMenu.children) {
      item.classList.toggle("active", item.dataset.value === mode);
    }
  }

  const closeMenu = () => {
    modeMenu.hidden = true;
  };

  $("modeBtn").onclick = () => {
    modeMenu.hidden = !modeMenu.hidden;
    renderMenu();
  };

  // Capture phase on the document: clicks on the host page never reach the
  // shadow root, and clicks inside it still expose the shadow nodes through
  // composedPath(), so one listener dismisses the menu from anywhere.
  document.addEventListener(
    "click",
    (e) => {
      if (!e.composedPath().includes($("modeWrap"))) closeMenu();
    },
    true
  );
  // The canvas binds Backspace/Delete to node deletion on document. Shadow DOM
  // retargets our events, so its "is the user in a text field?" guard sees the
  // host element instead of this textarea and preventDefaults the keystroke —
  // which is why typing worked but deleting did not. Key events must not leave
  // the widget. Bubble phase, so our own handlers above still run first.
  for (const type of ["keydown", "keyup", "keypress"]) {
    root.addEventListener(type, (e) => {
      if (type === "keydown" && e.key === "Escape") closeMenu();
      e.stopPropagation();
    });
  }

  chrome.storage.sync.get({ mode: "auto" }).then((saved) => {
    mode = saved.mode;
    const found = MODES.find((m) => m.value === mode) || MODES[0];
    modeLabel.textContent = found.label;
    renderMenu();
  });

  // ------------------------------------------------------------ chrome ui ---
  function setOpen(open) {
    root.classList.toggle("open", open);
    closeMenu();
    if (open) {
      input.focus();
      scroll();
    }
  }

  $("launcher").onclick = () => setOpen(!root.classList.contains("open"));
  $("hide").onclick = () => setOpen(false);
  $("newThread").onclick = () => {
    threadId = crypto.randomUUID();
    log.innerHTML = "";
    addNote(`New conversation (${threadId.slice(0, 8)}).`);
  };

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg.type === "toggle-panel") setOpen(!root.classList.contains("open"));
  });

  function refreshHealth() {
    chrome.runtime.sendMessage({ type: "health" }, (res) => {
      const ok = res && res.ok;
      dot.className = `dot ${ok ? "up" : "down"}`;
      statusEl.textContent = ok ? res.model : "server offline";
      statusEl.title = ok ? "" : (res && res.error) || "";
    });
  }
  refreshHealth();

  // -------------------------------------------------------------- compose ---
  input.addEventListener("input", () => {
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 160)}px`;
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  });
  $("send").onclick = send;
  $("attach").onclick = () => $("file").click();
  $("file").onchange = async (e) => {
    for (const file of e.target.files) {
      if (file.size > MAX_FILE_BYTES) {
        addNote(`${file.name} is larger than 5 MB and was skipped.`);
        continue;
      }
      pendingFiles.push(await readFile(file));
    }
    e.target.value = "";
    renderChips();
  };

  function readFile(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () =>
        resolve({
          name: file.name,
          type: file.type,
          b64: String(reader.result).split(",")[1],
        });
      reader.onerror = () => reject(reader.error);
      reader.readAsDataURL(file);
    });
  }

  function renderChips() {
    chips.innerHTML = "";
    pendingFiles.forEach((file, i) => {
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.textContent = file.name;
      const remove = document.createElement("button");
      remove.textContent = "×";
      remove.onclick = () => {
        pendingFiles.splice(i, 1);
        renderChips();
      };
      chip.appendChild(remove);
      chips.appendChild(chip);
    });
  }

  // --------------------------------------------------------------- stream ---
  function send() {
    if (busy) return;
    const text = input.value.trim();
    if (!text && !pendingFiles.length) return;

    const files = pendingFiles;
    pendingFiles = [];
    renderChips();
    input.value = "";
    input.style.height = "auto";
    setBusy(true);

    const names = files.map((f) => f.name).join(", ");
    addBubble("user", text || `Sent ${names}`);
    if (text && names) addNote(`Attached ${names}`);

    const trace = document.createElement("div");
    trace.className = "trace";
    log.appendChild(trace);
    const nodes = [];
    let bubble = null;

    const port = chrome.runtime.connect({ name: "aba-chat" });
    const keepalive = setInterval(() => {
      try {
        port.postMessage({ type: "ping" });
      } catch {
        clearInterval(keepalive);
      }
    }, 20000);

    port.onMessage.addListener((ev) => {
      if (ev.type === "node") {
        nodes.push(ev.name);
        trace.textContent = `→ ${nodes.join(" → ")}`;
      } else if (ev.type === "token") {
        if (!bubble) bubble = addBubble("bot", "");
        bubble.textContent += ev.content;
        scroll();
      } else if (ev.type === "lint") {
        addLint(ev);
      } else if (ev.type === "flow_json") {
        addFlowCard(ev.payload);
      } else if (ev.type === "error") {
        addBubble("bot error", ev.message);
      } else if (ev.type === "done") {
        if (!nodes.length) trace.remove();
        clearInterval(keepalive);
        port.disconnect();
        setBusy(false);
      }
    });

    port.onDisconnect.addListener(() => {
      clearInterval(keepalive);
      setBusy(false);
    });

    port.postMessage({ type: "send", message: text, threadId, mode, files });
  }

  function setBusy(value) {
    busy = value;
    $("send").disabled = value;
    root.classList.toggle("busy", value);
  }

  // ------------------------------------------------------------ rendering ---
  function scroll() {
    log.scrollTop = log.scrollHeight;
  }

  function addBubble(cls, text) {
    const el = document.createElement("div");
    el.className = `msg ${cls}`;
    el.textContent = text;
    log.appendChild(el);
    scroll();
    return el;
  }

  function addNote(text) {
    const el = document.createElement("div");
    el.className = "note";
    el.textContent = text;
    log.appendChild(el);
    scroll();
  }

  function addLint(ev) {
    const wrap = document.createElement("div");
    wrap.className = "msg lint";
    const head = document.createElement("b");
    head.className = ev.ok ? "ok" : "bad";
    head.textContent = ev.ok
      ? `Validation passed — ${ev.summary}`
      : `Validation failed — ${ev.summary}`;
    wrap.appendChild(head);
    if (ev.issues && ev.issues.length) {
      const list = document.createElement("ul");
      for (const issue of ev.issues) {
        const li = document.createElement("li");
        li.className = issue.severity === "error" ? "bad" : "warn";
        li.textContent = `[${issue.code}] ${issue.message}`;
        list.appendChild(li);
      }
      wrap.appendChild(list);
    }
    log.appendChild(wrap);
    scroll();
  }

  function addFlowCard(flow) {
    const nodes = flow?.data?.nodes?.length ?? 0;
    const edges = flow?.data?.edges?.length ?? 0;

    const card = document.createElement("div");
    card.className = "msg card";
    const title = document.createElement("b");
    title.textContent = flow.name || "Untitled flow";
    const meta = document.createElement("small");
    meta.textContent = `${nodes} nodes · ${edges} edges`;

    const actions = document.createElement("div");
    actions.className = "actions";
    const insert = document.createElement("button");
    insert.className = "primary";
    insert.textContent = "Insert into canvas";
    const copy = document.createElement("button");
    copy.textContent = "Copy JSON";
    actions.append(insert, copy);

    const result = document.createElement("div");
    result.className = "result";

    copy.onclick = async () => {
      await navigator.clipboard.writeText(JSON.stringify(flow, null, 2));
      copy.textContent = "Copied";
      setTimeout(() => (copy.textContent = "Copy JSON"), 1200);
    };

    insert.onclick = async () => {
      insert.disabled = true;
      result.className = "result";
      result.textContent = "Creating the flow on the platform…";
      try {
        const created = await createFlow(flow);
        result.className = "result ok";
        result.textContent = "";
        result.append(`Created "${created.name || flow.name}". `);
        if (created.id) {
          const open = document.createElement("a");
          open.href = `/flow/${created.id}`;
          open.textContent = "Open it";
          result.appendChild(open);
          result.append(" — or refresh the canvas to see it in the list.");
        } else {
          result.append("Refresh the canvas to see it.");
        }
      } catch (err) {
        result.className = "result bad";
        result.textContent = `Could not insert: ${err.message} — use Copy JSON and import it from the platform instead.`;
        insert.disabled = false;
      }
    };

    card.append(title, meta, actions, result);
    log.appendChild(card);
    scroll();
  }

  // -------------------------------------------------------------- platform ---
  async function createFlow(flow) {
    const settings = await chrome.storage.sync.get({ platformApiBase: "", apiKey: "" });
    const base = (settings.platformApiBase || location.origin).replace(/\/$/, "");
    const headers = { "Content-Type": "application/json" };
    if (settings.apiKey) headers["x-api-key"] = settings.apiKey;
    const folderId = detectFolderId();

    const attempt = (name) => {
      const body = {
        name,
        description: flow.description || "",
        data: flow.data,
        endpoint_name: flow.endpoint_name ?? null,
        is_component: false,
      };
      if (folderId) body.folder_id = folderId;
      return fetch(`${base}/api/v1/flows/`, {
        method: "POST",
        headers,
        credentials: "include",
        body: JSON.stringify(body),
      });
    };

    let res = await attempt(flow.name);
    if (res.status === 400 || res.status === 409) {
      // Most often a name collision — retry once under a distinct name.
      res = await attempt(`${flow.name} ${new Date().toTimeString().slice(0, 8)}`);
    }
    if (!res.ok) {
      const detail = (await res.text()).slice(0, 200);
      throw new Error(`${res.status} ${res.statusText} ${detail}`.trim());
    }
    return res.json();
  }

  function detectFolderId() {
    const match = location.pathname.match(
      /\/(?:folder|folders|project|projects)\/([0-9a-f-]{36})/i
    );
    return match ? match[1] : null;
  }

  addNote("Ready. Ask a question, attach a spec, or describe a flow to build.");
})();
