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

  // Replaced by the saved id once storage answers (see restoreThread), so the
  // same conversation continues after a page reload.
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

  // Reloading or updating the extension orphans this script: every chrome.*
  // call then throws "Extension context invalidated". Detect it up front and
  // ask for a page refresh instead of failing with an uncaught error.
  const alive = () => Boolean(chrome.runtime?.id);
  let staleShown = false;
  function stale() {
    if (alive()) return false;
    if (!staleShown) {
      staleShown = true;
      addBubble("bot error", "Dalida AI was reloaded or updated. Refresh this page to reconnect.");
    }
    return true;
  }

  // ----------------------------------------------------------- mode pills ---
  for (const option of MODES) {
    const item = document.createElement("button");
    item.className = "menu-item";
    item.dataset.value = option.value;
    item.innerHTML = `<b>${option.label}</b><small>${option.hint}</small>`;
    item.onclick = () => {
      mode = option.value;
      modeLabel.textContent = option.label;
      if (alive()) chrome.storage.sync.set({ mode });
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
    if (busy || stale()) return;
    threadId = crypto.randomUUID();
    chrome.storage.local.set({ threadId });
    log.innerHTML = "";
    addNote(`New conversation (${threadId.slice(0, 8)}).`);
  };

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg.type === "toggle-panel") setOpen(!root.classList.contains("open"));
  });

  function refreshHealth() {
    if (!alive()) return;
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
  $("file").onchange = async () => {
    // Not e.target: once this handler awaits, the event has finished dispatching
    // and the browser has reset its target to null (it sat in a shadow root).
    // Copy the list first too, since clearing the input empties the live one.
    const picker = $("file");
    const picked = Array.from(picker.files);
    picker.value = "";
    for (const file of picked) {
      if (file.size > MAX_FILE_BYTES) {
        addNote(`${file.name} is larger than 5 MB and was skipped.`);
        continue;
      }
      pendingFiles.push(await readFile(file));
    }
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
    if (busy || stale()) return;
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
    // The first node event only arrives once the supervisor has finished, so
    // show something immediately rather than a silent gap.
    trace.textContent = "thinking…";
    log.appendChild(trace);
    const nodes = [];
    let bubble = null;
    let finished = false;

    // Reloading the extension orphans this content script: connect() then
    // throws "Extension context invalidated", and without this guard the
    // widget would sit busy forever with no reply and no error.
    let port;
    try {
      port = chrome.runtime.connect({ name: "aba-chat" });
    } catch {
      trace.remove();
      addBubble("bot error", "Dalida AI was reloaded or updated. Refresh this page to reconnect.");
      setBusy(false);
      return;
    }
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
        finished = true;
        if (!nodes.length) trace.remove();
        clearInterval(keepalive);
        port.disconnect();
        setBusy(false);
      }
    });

    port.onDisconnect.addListener(() => {
      clearInterval(keepalive);
      if (!finished) {
        if (!nodes.length) trace.remove();
        addBubble("bot error", "Lost the connection to the assistant before it finished. Try again, or refresh this page.");
      }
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
        const sent = nodes;
        const saved = created?.data?.nodes?.length;
        if (created?.data && saved !== sent) {
          // Created, but the platform kept fewer nodes than we sent. Do not
          // navigate to what would look like a blank canvas.
          result.className = "result bad";
          result.textContent = `The platform created "${created.name || flow.name}" but kept ${saved ?? 0} of ${sent} nodes. Use Copy JSON and import it from the platform instead.`;
          return;
        }
        result.className = "result ok";
        result.textContent = `Created "${created.name || flow.name}". Opening it…`;
        // Open the new flow itself: reloading the current page would just show
        // whichever flow is already on screen. The conversation is saved on the
        // server, so restoreThread() brings the chat back on the new page.
        setTimeout(() => {
          if (created.id) location.assign(`/flow/${created.id}`);
          else location.reload();
        }, 1000);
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
    if (!alive()) throw new Error("the extension was reloaded — refresh this page first");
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

  // ---------------------------------------------------------- persistence ---
  // The thread id lives in extension storage and the conversation itself on the
  // server, so a reload (the canvas refreshes after "Insert into canvas") picks
  // up where the user left off. Flow cards are not replayed: the reply text is.
  async function restoreThread() {
    setBusy(true);
    try {
      const saved = await chrome.storage.local.get({ threadId: null });
      if (!saved.threadId) {
        chrome.storage.local.set({ threadId });
        return;
      }
      threadId = saved.threadId;
      const res = await new Promise((resolve) =>
        chrome.runtime.sendMessage({ type: "history", threadId }, resolve)
      );
      if (res && res.ok && res.messages.length) {
        log.innerHTML = "";
        for (const m of res.messages) {
          addBubble(m.role === "user" ? "user" : "bot", m.content);
        }
        addNote("Conversation restored.");
      } else if (res && !res.ok) {
        addNote(`Could not restore the previous conversation: ${res.error}`);
      }
    } catch {
      // Extension reloaded under us; the next send reports it.
    } finally {
      setBusy(false);
    }
  }

  addNote("Ready. Ask a question, attach a spec, or describe a flow to build.");
  restoreThread();
})();
