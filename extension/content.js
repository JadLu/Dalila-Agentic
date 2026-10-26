/**
 * In-page chat panel for the ABA Fusion canvas.
 *
 * Talks to the LangGraph server through the background worker and inserts a
 * finished flow into the platform by creating it through the platform's own
 * API, using the session the user is already logged in with. Runs on both
 * canvases: agentic flows (Langflow, /api/v1/flows) and automation workflows
 * (F-Automation, /graphs); each turn tells the server which one is open.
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
  const WELCOME = "Salam Ana Dalila bech n9dr n3awnk lyuma :)";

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
        <h1>Dalila</h1>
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
    <input type="file" id="file" multiple hidden accept="${ACCEPT}">
  `;
  shadow.appendChild(root);

  // The launcher is a robot, not a round button. It lives outside .widget so it
  // can roam the viewport while the panel stays anchored in the corner.
  const bot = document.createElement("button");
  bot.className = "mascot";
  bot.id = "launcher";
  bot.setAttribute("aria-label", "Open Dalila chat");
  bot.setAttribute("aria-expanded", "false");
  bot.innerHTML = `
    <svg class="robot" viewBox="0 0 64 64" width="72" height="72" aria-hidden="true" focusable="false">
      <ellipse class="shadow" cx="32" cy="61" rx="13" ry="2.5"/>
      <g class="float">
        <rect x="21" y="45" width="22" height="12" rx="6" class="body"/>
        <circle class="core" cx="32" cy="51" r="2.2"/>
        <g class="head-g">
          <line x1="32" y1="11" x2="32" y2="5" stroke="#d8c8ff" stroke-width="2" stroke-linecap="round"/>
          <circle class="tip" cx="32" cy="4.5" r="3.2"/>
          <rect x="3" y="21" width="6" height="14" rx="3" class="body"/>
          <rect x="55" y="21" width="6" height="14" rx="3" class="body"/>
          <rect x="7" y="10" width="50" height="38" rx="15" class="head"/>
          <path d="M14 22a15 15 0 0 1 15-12h6a15 15 0 0 1 15 12c-10-5-26-5-36 0z" fill="#fff" opacity=".14"/>
          <g class="face">
            <rect x="13" y="17" width="38" height="24" rx="11" fill="#0f1117"/>
            <g class="eyes">
              <ellipse class="eye" cx="24.5" cy="28" rx="3.4" ry="4.4"/>
              <ellipse class="eye" cx="39.5" cy="28" rx="3.4" ry="4.4"/>
            </g>
            <path class="mouth" d="M27 35.5q5 3 10 0" fill="none" stroke-width="1.8" stroke-linecap="round"/>
          </g>
        </g>
      </g>
    </svg>
    <span class="mascot-label">Ask Dalila</span>`;
  shadow.appendChild(bot);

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
      addBubble("bot error", "Dalila was reloaded or updated. Refresh this page to reconnect.");
    }
    return true;
  }

  // ----------------------------------------------------------------- robot ---
  // The robot stays put in the corner; only its face follows the cursor. Head,
  // visor and eyes shift by different amounts (and the head tilts a little), so
  // it reads as turning toward you rather than as eyes sliding around.
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const GAZE_EASE = 0.16; // fraction of the remaining turn covered per 16.7 ms
  let cursor = null;
  let gaze = { x: 0, y: 0 };
  let frame = 0;
  let lastTime = 0;

  function lookTick(now) {
    frame = 0;
    const dt = Math.min(50, now - (lastTime || now));
    lastTime = now;
    const k = 1 - Math.pow(1 - GAZE_EASE, dt / 16.7);

    // Direction to the cursor, strongest once it is more than ~120px away.
    let tx = 0;
    let ty = 0;
    if (cursor && !reduceMotion.matches) {
      const r = bot.getBoundingClientRect();
      const dx = cursor.x - (r.left + r.width / 2);
      const dy = cursor.y - (r.top + r.height / 2);
      const d = Math.hypot(dx, dy) || 1;
      const strength = Math.min(1, d / 120);
      tx = (dx / d) * strength;
      ty = (dy / d) * strength;
    }
    gaze = { x: gaze.x + (tx - gaze.x) * k, y: gaze.y + (ty - gaze.y) * k };

    const set = (name, value) => bot.style.setProperty(name, value.toFixed(2));
    set("--hx", gaze.x * 2.2); // head
    set("--hy", gaze.y * 1.6);
    set("--tilt", gaze.x * 7);
    set("--fx", gaze.x * 3.2); // visor, further than the head
    set("--fy", gaze.y * 2.4);
    set("--ex", gaze.x * 3); // eyes, furthest
    set("--ey", gaze.y * 2.2);

    if (Math.hypot(tx - gaze.x, ty - gaze.y) > 0.004) wake();
  }

  function wake() {
    if (!frame) frame = requestAnimationFrame(lookTick);
  }

  document.addEventListener(
    "pointermove",
    (e) => {
      if (e.pointerType !== "mouse") return;
      cursor = { x: e.clientX, y: e.clientY };
      wake();
    },
    { passive: true, capture: true }
  );
  // Cursor left the window: look straight ahead again.
  document.documentElement.addEventListener("mouseleave", () => {
    cursor = null;
    wake();
  });
  window.addEventListener("resize", wake); // the robot's own position moved
  reduceMotion.addEventListener("change", wake);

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
    for (const el of [root, bot]) {
      el.addEventListener(type, (e) => {
        if (type === "keydown" && e.key === "Escape") closeMenu();
        e.stopPropagation();
      });
    }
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
    bot.classList.toggle("open", open);
    bot.setAttribute("aria-expanded", String(open));
    bot.setAttribute("aria-label", open ? "Close Dalila chat" : "Open Dalila chat");
    closeMenu();
    if (open) {
      input.focus();
      scroll();
    }
  }

  bot.onclick = () => setOpen(!root.classList.contains("open"));
  $("hide").onclick = () => setOpen(false);
  $("newThread").onclick = () => {
    if (busy || stale()) return;
    chrome.runtime.sendMessage({ type: "forget", threadId }, () => void chrome.runtime.lastError);
    threadId = crypto.randomUUID();
    chrome.storage.local.set({ threadId });
    log.innerHTML = "";
    addWelcome();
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
      addBubble("bot error", "Dalila was reloaded or updated. Refresh this page to reconnect.");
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
        // The JSON says which platform it is for; an older server sends no
        // platform and can only build agentic flows.
        const kind = Array.isArray(ev.payload?.connections) ? "automation" : "agentic";
        addFlowCard(ev.payload, kind);
        if (!ev.platform && pagePlatform() === "automation") {
          addBubble("bot error", "The Dalila server you are connected to is out of date: it cannot build automation workflows yet. Redeploy it (or point the extension settings at an updated server), then ask again.");
        }
      } else if (ev.type === "error") {
        addBubble("bot error", ev.message);
      } else if (ev.type === "done") {
        finished = true;
        if (bubble) renderRich(bubble, bubble.textContent);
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

    port.postMessage({ type: "send", message: text, threadId, mode, files, platform: pagePlatform() });
  }

  function setBusy(value) {
    busy = value;
    $("send").disabled = value;
    root.classList.toggle("busy", value);
    bot.classList.toggle("busy", value);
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

  function addWelcome() {
    addBubble("bot", WELCOME);
    addNote("Ask a question, attach a spec, or describe a flow to build.");
  }

  // Bold is the only markup replies use (e.g. the confidence line). Built from
  // text nodes and <b> elements, never innerHTML, so model output can't inject
  // markup into the page.
  function renderRich(el, text) {
    el.textContent = "";
    for (const part of text.split(/(\*\*[^*\n]+\*\*)/)) {
      if (/^\*\*[^*\n]+\*\*$/.test(part)) {
        const b = document.createElement("b");
        b.textContent = part.slice(2, -2);
        el.appendChild(b);
      } else if (part) {
        el.appendChild(document.createTextNode(part));
      }
    }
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

  // Which canvas this page is: the agentic one (Langflow, /flow) or the
  // automation one (F-Automation, stg-orch…/automation). Sent with every turn
  // so Dalila builds for the canvas the user is on.
  function pagePlatform() {
    if (/(^|\.)stg-orch\.|(^|\.)orch\./.test(location.hostname) || location.pathname.startsWith("/automation")) {
      return "automation";
    }
    if (/agentic/.test(location.hostname) || location.pathname.startsWith("/flow")) return "agentic";
    return null;
  }

  const CANVAS = {
    agentic: "the agentic canvas (stg-agentic.abafusion.ai)",
    automation: "the automation canvas (stg-orch.abafusion.ai/automation)",
  };

  function addFlowCard(flow, kind = "agentic") {
    const automation = kind === "automation";
    const nodes = (automation ? flow?.nodes : flow?.data?.nodes)?.length ?? 0;
    const edges = (automation ? flow?.connections : flow?.data?.edges)?.length ?? 0;

    const card = document.createElement("div");
    card.className = "msg card";
    const title = document.createElement("b");
    title.textContent = flow.name || (automation ? "Untitled workflow" : "Untitled flow");
    const meta = document.createElement("small");
    meta.textContent = `${automation ? "Automation workflow" : "Agentic flow"} · ${nodes} nodes · ${edges} ${automation ? "connections" : "edges"}`;

    const actions = document.createElement("div");
    actions.className = "actions";
    const insert = document.createElement("button");
    insert.className = "primary";
    insert.textContent = "Insert into canvas";
    const copy = document.createElement("button");
    copy.textContent = "Copy JSON";
    const download = document.createElement("button");
    download.textContent = "Download JSON";
    actions.append(insert, copy, download);

    const result = document.createElement("div");
    result.className = "result";

    // Same structure as the exports each platform produces (an automation
    // export is a list of graphs), so the file imports like any of them.
    const exported = () => JSON.stringify(automation ? [flow] : flow, null, 2);

    copy.onclick = async () => {
      await navigator.clipboard.writeText(exported());
      copy.textContent = "Copied";
      setTimeout(() => (copy.textContent = "Copy JSON"), 1200);
    };

    download.onclick = () => {
      const blob = new Blob([exported()], { type: "application/json" });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = `${(flow.name || "flow").replace(/[\\/:*?"<>|]+/g, " ").trim()}.json`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    };

    if (pagePlatform() !== kind) {
      // Each platform only accepts its own format: inserting here would fail.
      insert.disabled = true;
      result.textContent = `Built for ${CANVAS[kind]}. Open it there and ask again to insert, or use Download JSON and import it.`;
    }

    insert.onclick = async () => {
      insert.disabled = true;
      result.className = "result";
      const openId = automation ? openGraphId() : openFlowId();
      result.textContent = openId ? "Adding the nodes to this canvas…" : "Creating it on the platform…";
      try {
        const saved = automation
          ? openId ? await addToOpenGraph(openId, flow) : await createGraph(flow)
          : openId ? await addToOpenFlow(openId, flow) : await createFlow(flow);
        result.className = "result ok";
        result.textContent = openId
          ? `Added ${nodes} nodes to this canvas. Reloading…`
          : `Created "${saved.name || flow.name}". Opening it…`;
        // The canvas only shows what the platform saved after a reload. With a
        // flow open, the URL stays the same; the chat comes back via restoreThread().
        setTimeout(() => {
          if (!openId && saved.id) location.assign(automation ? `/automation/${encodeURIComponent(saved.id)}` : `/flow/${saved.id}`);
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
  async function platform(path, init = {}) {
    if (!alive()) throw new Error("the extension was reloaded — refresh this page first");
    const settings = {
      ...(await chrome.storage.sync.get({ platformApiBase: "" })),
      ...(await chrome.storage.local.get({ apiKey: "" })),
    };
    const base = (settings.platformApiBase || location.origin).replace(/\/$/, "");
    const headers = { "Content-Type": "application/json" };
    if (settings.apiKey) headers["x-api-key"] = settings.apiKey;
    const send = () => fetch(`${base}${path}`, { ...init, headers, credentials: "include" });

    let res = await send();
    if (res.status === 401) {
      // The platform's access token is short-lived and its own client renews it
      // on a 401; a bare fetch has no such interceptor, so do the same here.
      const renewed = await fetch(`${base}/api/v1/refresh`, {
        method: "POST",
        headers,
        credentials: "include",
      }).catch(() => null);
      if (!renewed || !renewed.ok) {
        throw new Error(
          "your platform session has expired — reload this page to sign in again, then retry (or set a Platform API key in the extension settings)"
        );
      }
      res = await send();
    }
    return res;
  }

  async function failure(res) {
    const detail = (await res.text()).slice(0, 200);
    return new Error(`${res.status} ${res.statusText} ${detail}`.trim());
  }

  // The flow open on the canvas: /flow/<id> (optionally /flow/<id>/folder/<id>).
  function openFlowId() {
    const match = location.pathname.match(/\/flow\/([0-9a-f-]{36})/i);
    return match ? match[1] : null;
  }

  function detectFolderId() {
    const match = location.pathname.match(
      /\/(?:folder|folders|project|projects)\/([0-9a-f-]{36})/i
    );
    return match ? match[1] : null;
  }

  // Adds the built nodes and edges to the flow that is open, below what it
  // already holds, and saves it on the platform. The open flow keeps its id,
  // name, project and existing nodes.
  async function addToOpenFlow(flowId, flow) {
    const res = await platform(`/api/v1/flows/${flowId}`);
    if (!res.ok) throw await failure(res);
    const current = await res.json();
    const data = current.data || {};
    const oldNodes = data.nodes || [];
    const oldEdges = data.edges || [];

    const taken = new Set(oldNodes.map((n) => n.id));
    const clash = (flow.data.nodes || []).find((n) => taken.has(n.id));
    if (clash) throw new Error(`this canvas already has a node "${clash.id}"`);

    // Shift the new nodes below the existing ones so nothing overlaps.
    let dy = 0;
    if (oldNodes.length) {
      const bottom = Math.max(...oldNodes.map((n) => (n.position?.y || 0) + (n.measured?.height || n.height || 400)));
      const top = Math.min(...flow.data.nodes.map((n) => n.position?.y || 0));
      dy = bottom + 150 - top;
    }
    const added = flow.data.nodes.map((n) => ({
      ...n,
      position: { x: n.position?.x || 0, y: (n.position?.y || 0) + dy },
    }));

    const body = {
      data: {
        ...data,
        nodes: [...oldNodes, ...added],
        edges: [...oldEdges, ...(flow.data.edges || [])],
        viewport: data.viewport || flow.data.viewport,
      },
    };
    const saved = await platform(`/api/v1/flows/${flowId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    });
    if (!saved.ok) throw await failure(saved);
    const result = await saved.json();
    const kept = result?.data?.nodes?.length;
    if (result?.data && kept !== oldNodes.length + added.length) {
      throw new Error(`the platform saved ${kept ?? 0} of ${oldNodes.length + added.length} nodes`);
    }
    return result;
  }

  // No flow open (projects page): create a new flow in the current project.
  async function createFlow(flow) {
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
      return platform("/api/v1/flows/", { method: "POST", body: JSON.stringify(body) });
    };

    let res = await attempt(flow.name);
    if (res.status === 400 || res.status === 409) {
      // Most often a name collision — retry once under a distinct name.
      res = await attempt(`${flow.name} ${new Date().toTimeString().slice(0, 8)}`);
    }
    if (!res.ok) throw await failure(res);
    const created = await res.json();
    const kept = created?.data?.nodes?.length;
    if (created?.data && kept !== flow.data.nodes.length) {
      throw new Error(`the platform created "${created.name || flow.name}" but kept ${kept ?? 0} of ${flow.data.nodes.length} nodes`);
    }
    return created;
  }

  // ------------------------------------------------------------ automation ---
  // The automation canvas (F-Automation) has its own API: /graphs, under the
  // VITE_AUTOMATION_API_URL its page loads from /config.js, authenticated by the
  // platform's session cookie. Same calls as its editor: GET and PATCH
  // /graphs/<id> to add to the open workflow, POST /graphs to create one.
  let orchBase = null;
  async function orchApiBase() {
    if (orchBase) return orchBase;
    let base = `${location.origin}/api`;
    try {
      const config = await (await fetch("/config.js", { credentials: "include" })).text();
      const found = config.match(/VITE_AUTOMATION_API_URL:\s*"([^"]+)"/);
      if (found) base = found[1];
    } catch {
      // keep the default
    }
    orchBase = base.replace(/\/$/, "");
    return orchBase;
  }

  async function orch(path, init = {}) {
    if (!alive()) throw new Error("the extension was reloaded — refresh this page first");
    const res = await fetch(`${await orchApiBase()}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json" },
      credentials: "include",
    });
    if (res.status === 401) {
      throw new Error("your platform session has expired — reload this page to sign in again, then retry");
    }
    return res;
  }

  // The workflow open on the automation canvas: /automation/<id>.
  function openGraphId() {
    const match = location.pathname.match(/^\/automation\/([^/?#]+)/);
    if (!match || ["workers", "new"].includes(match[1])) return null;
    return decodeURIComponent(match[1]);
  }

  const escapeRegExp = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

  // Nodes read each other by label ({"$expr": …, "node": <label>} and
  // outputs?.['<label>'] in code), so a label the open workflow already uses is
  // renamed, and every reference to it in the inserted nodes follows.
  function relabel(nodes, taken) {
    const renames = new Map();
    for (const node of nodes) {
      const label = node.data.label;
      if (!taken.has(label)) {
        taken.add(label);
        continue;
      }
      let n = 2;
      while (taken.has(`${label} ${n}`)) n++;
      renames.set(label, `${label} ${n}`);
      taken.add(`${label} ${n}`);
    }
    if (!renames.size) return nodes;
    const fix = (value) => {
      if (Array.isArray(value)) return value.map(fix);
      if (value && typeof value === "object") {
        const out = {};
        for (const [k, v] of Object.entries(value)) out[k] = fix(v);
        if (out.$expr && renames.has(out.node)) out.node = renames.get(out.node);
        return out;
      }
      if (typeof value === "string") {
        let text = value;
        for (const [from, to] of renames) {
          const q = escapeRegExp(from);
          text = text.replace(new RegExp(`(outputs\\??\\.?\\[\\s*)(['"])${q}\\2`, "g"), `$1$2${to}$2`);
          if (/^[A-Za-z_$][\w$]*$/.test(from)) {
            text = text.replace(new RegExp(`(outputs\\??\\.)${q}\\b`, "g"), `outputs?.['${to}']`);
          }
        }
        return text;
      }
      return value;
    };
    return nodes.map((node) => ({
      ...node,
      data: {
        ...node.data,
        label: renames.get(node.data.label) || node.data.label,
        parameters: fix(node.data.parameters || {}),
      },
    }));
  }

  async function addToOpenGraph(graphId, flow) {
    const res = await orch(`/graphs/${encodeURIComponent(graphId)}`);
    if (!res.ok) throw await failure(res);
    const current = await res.json();
    const oldNodes = current.nodes || [];
    const oldConnections = current.connections || [];

    const taken = new Set(oldNodes.map((n) => n.id));
    const clash = (flow.nodes || []).find((n) => taken.has(n.id));
    if (clash) throw new Error(`this workflow already has a node "${clash.id}"`);

    let added = relabel(flow.nodes, new Set(oldNodes.map((n) => n.data?.label)));
    if (oldNodes.length) {
      const bottom = Math.max(...oldNodes.map((n) => (n.position?.y || 0) + (n.height || 64)));
      const top = Math.min(...added.map((n) => n.position?.y || 0));
      const dy = bottom + 200 - top;
      added = added.map((n) => ({ ...n, position: { x: n.position?.x || 0, y: (n.position?.y || 0) + dy } }));
    }

    // What the editor itself sends when it saves: the graph with new nodes and
    // connections, its variables and secrets left out (they are kept as they are).
    const body = { ...current, nodes: [...oldNodes, ...added], connections: [...oldConnections, ...flow.connections] };
    delete body.variables;
    delete body.secrets;
    const saved = await orch(`/graphs/${encodeURIComponent(graphId)}`, { method: "PATCH", body: JSON.stringify(body) });
    if (!saved.ok) throw await failure(saved);
    const result = await saved.json().catch(() => ({}));
    const kept = result?.nodes?.length;
    if (kept !== undefined && kept !== oldNodes.length + added.length) {
      throw new Error(`the platform saved ${kept} of ${oldNodes.length + added.length} nodes`);
    }
    return result;
  }

  async function createGraph(flow) {
    const res = await orch("/graphs", {
      method: "POST",
      body: JSON.stringify({ name: flow.name, nodes: flow.nodes, connections: flow.connections, variables: {} }),
    });
    if (!res.ok) throw await failure(res);
    const created = await res.json();
    const kept = created?.nodes?.length;
    if (kept !== undefined && kept !== flow.nodes.length) {
      throw new Error(`the platform created "${created.name || flow.name}" but kept ${kept} of ${flow.nodes.length} nodes`);
    }
    return created;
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
        addBubble("bot", WELCOME);
        for (const m of res.messages) {
          const el = addBubble(m.role === "user" ? "user" : "bot", m.content);
          if (m.role !== "user") renderRich(el, m.content);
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

  addWelcome();
  restoreThread();
})();
