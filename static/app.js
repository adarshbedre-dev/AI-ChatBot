const STORAGE_KEY = "emo_bot_server_url";
const THEME_KEY = "pippo_ui_theme";
const SIDEBAR_KEY = "pippo_sidebar_open";
const MANUAL_THEMES = new Set(["cyber", "spotify", "sunset", "sakura", "paper"]);
const VALID_THEMES = new Set([
  "cyber",
  "spotify",
  "sunset",
  "sakura",
  "paper",
  "girlfriend",
  "tsundere",
  "bro",
  "mature",
  "coach",
]);

const state = {
  baseUrl: "",
  theme: "cyber",
  manualTheme: "cyber",
  persona: "pippo",
  personaMeta: null,
  sidebarOpen: true,
  activeView: "assistant",
  ownerVerified: false,
  shuttingDown: false,
  botName: "PIPPO",
  userTitle: "Master",
  identity: {},
  filter: "all",
  query: "",
  sessionId: null,
  liveSessionId: null,
  autoSessionApplied: false,
  sessions: [],
  turns: [],
  total: 0,
  editingId: null,
  apps: [],
  websites: [],
  ws: null,
  reconnectDelay: 1000,
  pingTimer: null,
  mediaRecorder: null,
  micChunks: [],
  isRecording: false,
};

const el = {
  appShell: document.getElementById("app-shell"),
  sidebarToggleBtn: document.getElementById("sidebar-toggle-btn"),
  sidebarCollapseBtn: document.getElementById("sidebar-collapse-btn"),
  brandTitle: document.getElementById("brand-title"),
  toggleIdentityBtn: document.getElementById("toggle-identity-btn"),
  identityForm: document.getElementById("identity-form"),
  idBotName: document.getElementById("id-bot-name"),
  idFullName: document.getElementById("id-full-name"),
  idUserTitle: document.getElementById("id-user-title"),
  idCreator: document.getElementById("id-creator"),
  idPersona: document.getElementById("id-persona"),
  identityCancelBtn: document.getElementById("identity-cancel-btn"),
  wsBadge: document.getElementById("ws-badge"),
  wsLabel: document.getElementById("ws-label"),
  emoOled: document.getElementById("emo-oled"),
  emoMouth: document.getElementById("emo-mouth"),
  emoSubtitle: document.getElementById("emo-subtitle"),
  statePill: document.getElementById("state-pill"),
  stateDetail: document.getElementById("state-detail"),
  telePort: document.getElementById("tele-port"),
  teleModel: document.getElementById("tele-model"),
  teleVoice: document.getElementById("tele-voice"),
  toggleHostBtn: document.getElementById("toggle-host-btn"),
  currentHostLabel: document.getElementById("current-host-label"),
  hostForm: document.getElementById("host-form"),
  hostInput: document.getElementById("host-input"),
  hostResetBtn: document.getElementById("host-reset-btn"),
  newChatBtn: document.getElementById("new-chat-btn"),
  exportJsonBtn: document.getElementById("export-json-btn"),
  exportCsvBtn: document.getElementById("export-csv-btn"),
  searchInput: document.getElementById("search-input"),
  filterPills: Array.from(document.querySelectorAll(".filter-pill")),
  sessionsList: document.getElementById("sessions-list"),
  activeSessionLabel: document.getElementById("active-session-label"),
  authPill: document.getElementById("auth-pill"),
  turnCount: document.getElementById("turn-count"),
  feed: document.getElementById("feed"),
  composer: document.getElementById("composer"),
  micBtn: document.getElementById("mic-btn"),
  promptInput: document.getElementById("prompt-input"),
  speakCheckbox: document.getElementById("speak-checkbox"),
  sendBtn: document.getElementById("send-btn"),
  themeChips: Array.from(document.querySelectorAll(".theme-chip")),
  personaChips: Array.from(document.querySelectorAll(".persona-chip")),
  viewTabs: Array.from(document.querySelectorAll(".view-tab")),
  assistantView: document.getElementById("assistant-view"),
  appsView: document.getElementById("apps-view"),
  appsGrid: document.getElementById("apps-grid"),
  webLaunchForm: document.getElementById("web-launch-form"),
  webTargetInput: document.getElementById("web-target-input"),
  webKindSelect: document.getElementById("web-kind-select"),
  siteShortcuts: document.getElementById("site-shortcuts"),
  mediaKeyBtns: Array.from(document.querySelectorAll(".media-key-btn")),
  toast: document.getElementById("toast"),
};

let toastTimer = null;

function showToast(message) {
  el.toast.textContent = message;
  el.toast.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.toast.classList.add("hidden"), 2600);
}

function getEffectiveBase() {
  if (state.baseUrl) return state.baseUrl.replace(/\/+$/, "");
  if (window.location.protocol.startsWith("http")) return window.location.origin;
  return "http://127.0.0.1:8000";
}

function apiUrl(path) {
  return `${getEffectiveBase()}${path}`;
}

function wsUrl(path) {
  const base = getEffectiveBase();
  return `${base.replace(/^http/i, "ws")}${path}`;
}

function applyTheme(name, { persist = true } = {}) {
  const chosen = VALID_THEMES.has(name) ? name : "cyber";
  state.theme = chosen;
  document.documentElement.setAttribute("data-theme", chosen);
  if (persist && MANUAL_THEMES.has(chosen)) {
    state.manualTheme = chosen;
    localStorage.setItem(THEME_KEY, chosen);
  }
  for (const chip of el.themeChips) {
    chip.classList.toggle("is-active", chip.dataset.themeChoice === chosen);
  }
}

function applyPersona(personaObj, { notify = false } = {}) {
  if (!personaObj || !personaObj.id) return;
  const prevId = state.persona;
  const nextId = String(personaObj.id).toLowerCase();
  state.persona = nextId;
  state.personaMeta = personaObj;

  document.documentElement.setAttribute("data-persona", nextId);
  if (el.emoOled) {
    el.emoOled.dataset.persona = nextId;
  }
  for (const chip of el.personaChips) {
    chip.classList.toggle("is-active", chip.dataset.personaChoice === nextId);
  }

  if (personaObj.ui_theme) {
    applyTheme(personaObj.ui_theme, { persist: false });
  } else {
    applyTheme(state.manualTheme || "cyber", { persist: false });
  }

  if (nextId !== "pippo") {
    state.ownerVerified = false;
    document.documentElement.setAttribute("data-master", "false");
    if (el.authPill) {
      el.authPill.classList.remove("is-master");
      el.authPill.textContent = `${personaObj.label} · Chat`;
      el.authPill.title = "Conversational character mode (switch to PIPPO for apps/Master mode)";
    }
    el.promptInput.placeholder = `Chat with ${personaObj.label} (say 'Back to Pippo' for apps)...`;
  } else {
    applyOwnerVerified(state.ownerVerified, state.identity.creator_name || "");
    el.promptInput.placeholder = `Ask ${state.botName} anything (or say 'Open Spotify', 'Open Chrome')...`;
  }

  if (prevId !== nextId) {
    renderFeed();
    if (notify) {
      showToast(`Character switched to ${personaObj.label}`);
    }
  }
}

async function selectPersona(personaId) {
  try {
    const res = await fetch(apiUrl("/api/persona"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ persona_id: personaId }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Could not switch character");
    if (data.persona) {
      applyPersona(data.persona, { notify: true });
    }
    if (data.owner_verified !== undefined && state.persona === "pippo") {
      applyOwnerVerified(data.owner_verified);
    }
  } catch (err) {
    showToast(err.message || "Could not switch character");
  }
}

function applySidebar(open) {
  state.sidebarOpen = Boolean(open);
  if (el.appShell) {
    el.appShell.classList.toggle("is-sidebar-collapsed", !state.sidebarOpen);
  }
  localStorage.setItem(SIDEBAR_KEY, state.sidebarOpen ? "1" : "0");
}

function switchView(viewName) {
  const target = viewName === "apps" ? "apps" : "assistant";
  state.activeView = target;
  for (const tab of el.viewTabs) {
    tab.classList.toggle("is-active", tab.dataset.view === target);
  }
  el.assistantView.classList.toggle("hidden", target !== "assistant");
  el.appsView.classList.toggle("hidden", target !== "apps");
  if (target === "apps" && !state.apps.length) {
    fetchApps();
  }
}

function updateHostUi() {
  if (!state.baseUrl) {
    el.currentHostLabel.textContent = "local";
    el.hostInput.value = "";
  } else {
    el.currentHostLabel.textContent = state.baseUrl.replace(/^https?:\/\//i, "");
    el.hostInput.value = state.baseUrl;
  }
}

function setWsBadge(live, label) {
  el.wsBadge.classList.toggle("is-live", live);
  el.wsBadge.classList.toggle("is-offline", !live);
  el.wsLabel.textContent = label;
}

function formatMasterLabel(creatorName) {
  const raw = String(creatorName || state.identity.creator_name || "Adarsh").trim();
  if (!raw) return "Master Adarsh";
  return /^master\b/i.test(raw) ? raw : `Master ${raw}`;
}

function applyOwnerVerified(verified, creatorName = "") {
  if (state.persona !== "pippo") {
    state.ownerVerified = false;
    document.documentElement.setAttribute("data-master", "false");
    return;
  }
  const next = Boolean(verified);
  const wasVerified = state.ownerVerified;
  state.ownerVerified = next;
  document.documentElement.setAttribute("data-master", next ? "true" : "false");
  const masterLabel = formatMasterLabel(creatorName);
  if (el.authPill) {
    el.authPill.classList.toggle("is-master", next);
    el.authPill.textContent = next ? masterLabel : "Guest";
    el.authPill.title = next
      ? `Verified as ${masterLabel} (apps & respectful mode active)`
      : "Guest mode — say your secret code to unlock Master mode";
  }
  if (!wasVerified && next) {
    showToast(`${masterLabel} verified`);
    renderFeed();
  } else if (wasVerified && !next) {
    showToast("Master mode terminated — switched to Guest");
    renderFeed();
  }
}

function applyIdentity(data) {
  if (data.bot_name) state.botName = data.bot_name;
  if (data.user_title) state.userTitle = data.user_title;
  state.identity = {
    bot_name: data.bot_name ?? state.identity.bot_name ?? state.botName,
    bot_full_name: data.bot_full_name ?? state.identity.bot_full_name ?? "",
    user_title: data.user_title ?? state.identity.user_title ?? state.userTitle,
    creator_name: data.creator_name ?? state.identity.creator_name ?? "",
    bot_personality: data.bot_personality ?? state.identity.bot_personality ?? "",
  };
  el.brandTitle.textContent = state.botName;
  document.title = `${state.botName} — Voice Assistant`;
  el.promptInput.placeholder = `Ask ${state.botName} anything (or say 'Open Spotify', 'Open Chrome')...`;
  if (data.bot_full_name) {
    el.brandTitle.title = data.bot_full_name;
  }
  if (el.authPill && state.ownerVerified) {
    el.authPill.textContent = formatMasterLabel(state.identity.creator_name);
  }
}

function applyStatus(payload) {
  const raw = String(payload.status || "OFFLINE").toUpperCase();
  const mapped = ["READY", "LISTENING", "THINKING", "SPEAKING", "ERROR", "OFFLINE"].includes(raw)
    ? raw.toLowerCase()
    : "offline";

  el.emoOled.dataset.state = mapped;
  el.statePill.textContent = raw;
  if (mapped !== "speaking") {
    el.emoSubtitle.textContent = "";
    el.emoMouth.classList.remove("is-open");
  }
  if (payload.detail !== undefined) {
    el.stateDetail.textContent = payload.detail || (raw === "READY" ? "Hold button to speak" : raw);
  }
  if (payload.port !== undefined) {
    el.telePort.textContent = payload.port || "Not connected";
  }
  if (payload.llm_model) {
    el.teleModel.textContent = payload.llm_model;
  }
  if (payload.tts_voice) {
    el.teleVoice.textContent = payload.tts_voice;
  }
  if (payload.bot_name || payload.user_title) {
    applyIdentity(payload);
  }
  if (payload.persona) {
    applyPersona(payload.persona);
  }
  if (payload.owner_verified !== undefined) {
    applyOwnerVerified(payload.owner_verified, payload.creator_name || "");
  }
  if (payload.session_id !== undefined && payload.session_id !== null) {
    state.liveSessionId = Number(payload.session_id);
    if (!state.autoSessionApplied) {
      state.autoSessionApplied = true;
      state.sessionId = state.liveSessionId;
      el.activeSessionLabel.textContent = "New Chat";
    }
  }
}

function formatTime(iso) {
  if (!iso) return "";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function matchesCurrentFilter(turn) {
  if (state.sessionId !== null && Number(turn.session_id) !== Number(state.sessionId)) {
    return false;
  }
  if (state.filter === "starred" && !turn.starred) return false;
  if (state.filter === "voice" && turn.source !== "voice") return false;
  if (state.filter === "desktop" && turn.source !== "desktop") return false;
  if (state.query) {
    const q = state.query.toLowerCase();
    const hay = `${turn.user_text} ${turn.ai_reply} ${turn.tags || ""} ${turn.note || ""}`.toLowerCase();
    if (!hay.includes(q)) return false;
  }
  return true;
}

function createEl(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function renderApps() {
  if (!el.appsGrid) return;
  el.appsGrid.innerHTML = "";
  for (const app of state.apps) {
    const tile = createEl("button", "app-tile");
    tile.type = "button";
    tile.appendChild(createEl("span", "app-tile-icon", app.icon || "⚡"));
    const meta = createEl("div", "app-tile-meta");
    meta.appendChild(createEl("span", "app-tile-name", app.label));
    meta.appendChild(createEl("span", "app-tile-cat", app.category || "app"));
    tile.appendChild(meta);
    tile.addEventListener("click", () => openDesktopApp(app.key));
    el.appsGrid.appendChild(tile);
  }

  if (el.siteShortcuts) {
    el.siteShortcuts.innerHTML = "";
    for (const site of state.websites) {
      const chip = createEl("button", "site-chip", site.key);
      chip.type = "button";
      chip.addEventListener("click", () => launchWebsite(site.key, "url"));
      el.siteShortcuts.appendChild(chip);
    }
  }
}

function renderSessions() {
  if (!el.sessionsList) return;
  el.sessionsList.innerHTML = "";

  if (state.liveSessionId !== null && !state.sessions.some((s) => Number(s.id) === Number(state.liveSessionId))) {
    const curBtn = createEl(
      "button",
      `session-item${Number(state.sessionId) === Number(state.liveSessionId) ? " is-active" : ""}`
    );
    curBtn.type = "button";
    curBtn.appendChild(createEl("div", "session-item-title", "New Chat (Current)"));
    curBtn.appendChild(createEl("div", "session-item-meta", "Active session"));
    curBtn.addEventListener("click", () => {
      state.sessionId = state.liveSessionId;
      el.activeSessionLabel.textContent = "New Chat";
      switchView("assistant");
      renderSessions();
      fetchTurns();
    });
    el.sessionsList.appendChild(curBtn);
  }

  for (const sess of state.sessions) {
    const isActive = state.sessionId !== null && Number(state.sessionId) === Number(sess.id);
    const btn = createEl("button", `session-item${isActive ? " is-active" : ""}`);
    btn.type = "button";
    const isCurrent = state.liveSessionId !== null && Number(sess.id) === Number(state.liveSessionId);
    const title = sess.preview ? String(sess.preview) : (isCurrent ? "New Chat" : `Session #${sess.id}`);
    btn.appendChild(createEl("div", "session-item-title", title));

    const meta = createEl("div", "session-item-meta");
    meta.appendChild(createEl("span", "", `${sess.turn_count || 0} msgs`));
    meta.appendChild(createEl("span", "", formatTime(sess.last_turn_at || sess.started_at)));
    btn.appendChild(meta);

    btn.addEventListener("click", () => {
      state.sessionId = sess.id;
      el.activeSessionLabel.textContent = title.length > 36 ? `${title.slice(0, 36)}...` : title;
      switchView("assistant");
      renderSessions();
      fetchTurns();
    });
    el.sessionsList.appendChild(btn);
  }

  const allBtn = createEl("button", `session-item${state.sessionId === null ? " is-active" : ""}`);
  allBtn.type = "button";
  allBtn.appendChild(createEl("div", "session-item-title", "All Conversations"));
  allBtn.appendChild(createEl("div", "session-item-meta", `${state.sessions.length} saved sessions`));
  allBtn.addEventListener("click", () => {
    state.sessionId = null;
    el.activeSessionLabel.textContent = "All Conversations";
    switchView("assistant");
    renderSessions();
    fetchTurns();
  });
  el.sessionsList.appendChild(allBtn);
}

function renderFeed() {
  el.feed.innerHTML = "";
  el.turnCount.textContent = String(state.total);

  if (!state.turns.length) {
    const empty = createEl(
      "div",
      "empty-state",
      state.query || state.filter !== "all"
        ? "No matching transcripts found."
        : `No conversations yet. Hold D2 on your Arduino, click 🎤, or type below.`
    );
    el.feed.appendChild(empty);
    return;
  }

  for (const turn of state.turns) {
    const card = createEl("article", `turn-card${turn.starred ? " is-starred" : ""}`);

    const userRow = createEl("div", "turn-user");
    const userRoleLabel =
      state.persona === "pippo"
        ? state.ownerVerified
          ? state.userTitle || "Master"
          : "Guest"
        : "You";
    userRow.appendChild(createEl("span", "turn-tag-role", userRoleLabel));
    userRow.appendChild(createEl("span", "", turn.user_text));
    card.appendChild(userRow);

    const aiRow = createEl("div", "turn-ai");
    aiRow.appendChild(createEl("span", "turn-tag-role ai", state.botName || "PIPPO"));
    aiRow.appendChild(createEl("span", "", turn.ai_reply));
    card.appendChild(aiRow);

    if (turn.note) {
      card.appendChild(createEl("div", "turn-note-preview", turn.note));
    }

    if (turn.tags) {
      const tagsRow = createEl("div", "turn-tags-row");
      for (const rawTag of turn.tags.split(",")) {
        const clean = rawTag.trim();
        if (clean) tagsRow.appendChild(createEl("span", "tag-chip", `#${clean}`));
      }
      if (tagsRow.childElementCount > 0) card.appendChild(tagsRow);
    }

    const meta = createEl("div", "turn-meta");
    const metaLeft = createEl("div", "meta-left");
    const bits = [
      formatTime(turn.created_at),
      turn.source === "voice" ? "voice" : "text",
    ];
    if (turn.llm_model) bits.push(turn.llm_model);
    if (turn.latency_ms) bits.push(`${(turn.latency_ms / 1000).toFixed(2)}s`);
    metaLeft.textContent = bits.join(" · ");

    const actions = createEl("div", "meta-actions");

    const starBtn = createEl(
      "button",
      `icon-btn${turn.starred ? " is-starred" : ""}`,
      turn.starred ? "★" : "☆"
    );
    starBtn.type = "button";
    starBtn.title = turn.starred ? "Unstar" : "Star for reference";
    starBtn.addEventListener("click", () => toggleStar(turn));

    const editBtn = createEl("button", "icon-btn", "✎");
    editBtn.type = "button";
    editBtn.title = "Edit tags & note";
    editBtn.addEventListener("click", () => {
      state.editingId = state.editingId === turn.id ? null : turn.id;
      renderFeed();
    });

    const delBtn = createEl("button", "icon-btn delete", "×");
    delBtn.type = "button";
    delBtn.title = "Delete turn";
    delBtn.addEventListener("click", () => deleteTurn(turn.id));

    actions.append(starBtn, editBtn, delBtn);
    meta.append(metaLeft, actions);
    card.appendChild(meta);

    if (state.editingId === turn.id) {
      const editForm = createEl("form", "edit-box");
      const tagsInput = document.createElement("input");
      tagsInput.type = "text";
      tagsInput.placeholder = "Tags (comma-separated)";
      tagsInput.value = turn.tags || "";

      const noteInput = document.createElement("input");
      noteInput.type = "text";
      noteInput.placeholder = "Reference note...";
      noteInput.value = turn.note || "";

      const saveBtn = createEl("button", "btn btn-primary btn-sm", "Save");
      saveBtn.type = "submit";
      editForm.append(tagsInput, noteInput, saveBtn);
      editForm.addEventListener("submit", (e) => {
        e.preventDefault();
        saveTurnMeta(turn.id, tagsInput.value, noteInput.value);
      });
      card.appendChild(editForm);
    }

    el.feed.appendChild(card);
  }
}

async function fetchStatus() {
  try {
    const res = await fetch(apiUrl("/api/status"));
    if (!res.ok) return;
    applyStatus(await res.json());
  } catch {
    applyStatus({ status: "OFFLINE", detail: "Cannot reach bot server" });
  }
}

async function fetchApps() {
  try {
    const res = await fetch(apiUrl("/api/apps"));
    if (!res.ok) return;
    const data = await res.json();
    state.apps = data.apps || [];
    state.websites = data.websites || [];
    renderApps();
  } catch {
    /* ignore */
  }
}

async function openDesktopApp(appName) {
  try {
    const res = await fetch(apiUrl("/api/apps/open"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ app_name: appName }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Failed to launch app");
    showToast(data.summary || `Opened ${appName}`);
  } catch (err) {
    showToast(err.message || "Could not launch app");
  }
}

async function launchWebsite(target, kind = "url") {
  try {
    const res = await fetch(apiUrl("/api/apps/url"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target, kind }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Failed to launch site");
    showToast(data.summary || "Opened browser");
  } catch (err) {
    showToast(err.message || "Could not open website");
  }
}

async function sendMediaKey(action) {
  try {
    const res = await fetch(apiUrl("/api/media/control"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Media key failed");
    showToast(data.summary || action);
  } catch (err) {
    showToast(err.message || "Media control failed");
  }
}

async function fetchSessions() {
  try {
    const res = await fetch(apiUrl("/api/sessions?limit=30"));
    if (!res.ok) return;
    const data = await res.json();
    state.sessions = data.items || [];
    renderSessions();
  } catch {
    /* ignore */
  }
}

async function fetchTurns() {
  const params = new URLSearchParams({ limit: "60" });
  if (state.query) params.set("q", state.query);
  if (state.filter === "starred") params.set("starred", "true");
  if (state.filter === "voice" || state.filter === "desktop") {
    params.set("source", state.filter);
  }
  if (state.sessionId !== null) {
    params.set("session_id", String(state.sessionId));
  }

  try {
    const res = await fetch(apiUrl(`/api/turns?${params.toString()}`));
    if (!res.ok) throw new Error("Failed to load turns");
    const data = await res.json();
    state.turns = data.items || [];
    state.total = data.total ?? state.turns.length;
    renderFeed();
  } catch (err) {
    showToast(err.message || "Could not load transcripts");
  }
}

async function toggleStar(turn) {
  try {
    const res = await fetch(apiUrl(`/api/turns/${turn.id}`), {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ starred: !turn.starred }),
    });
    if (!res.ok) throw new Error("Update failed");
    const { turn: updated } = await res.json();
    upsertTurn(updated);
  } catch {
    showToast("Could not update star");
  }
}

async function saveTurnMeta(id, tags, note) {
  try {
    const res = await fetch(apiUrl(`/api/turns/${id}`), {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tags, note }),
    });
    if (!res.ok) throw new Error("Save failed");
    const { turn: updated } = await res.json();
    state.editingId = null;
    upsertTurn(updated);
    showToast("Saved note");
  } catch {
    showToast("Could not save note");
  }
}

async function deleteTurn(id) {
  try {
    const res = await fetch(apiUrl(`/api/turns/${id}`), { method: "DELETE" });
    if (!res.ok) throw new Error("Delete failed");
    state.turns = state.turns.filter((t) => t.id !== id);
    state.total = Math.max(0, state.total - 1);
    renderFeed();
    fetchSessions();
  } catch {
    showToast("Could not delete turn");
  }
}

function upsertTurn(turn) {
  const idx = state.turns.findIndex((t) => t.id === turn.id);
  const keep = matchesCurrentFilter(turn);
  if (idx >= 0) {
    if (keep) {
      state.turns[idx] = turn;
    } else {
      state.turns.splice(idx, 1);
    }
  } else if (keep) {
    state.turns.unshift(turn);
    state.total += 1;
  }
  renderFeed();
}

function connectWebSocket() {
  if (state.ws) {
    try {
      state.ws.close();
    } catch {
      /* ignore */
    }
  }
  clearInterval(state.pingTimer);

  const socket = new WebSocket(wsUrl("/ws/live"));
  state.ws = socket;

  socket.addEventListener("open", () => {
    state.reconnectDelay = 1000;
    setWsBadge(true, "Live");
    state.pingTimer = setInterval(() => {
      if (socket.readyState === WebSocket.OPEN) {
        socket.send("ping");
      }
    }, 20000);
  });

  socket.addEventListener("message", (event) => {
    let msg;
    try {
      msg = JSON.parse(event.data);
    } catch {
      return;
    }

    if (msg.type === "status") {
      applyStatus(msg);
    } else if (msg.type === "subtitle") {
      el.emoOled.dataset.state = "speaking";
      el.statePill.textContent = "SPEAKING";
      el.emoSubtitle.textContent = msg.text || "";
      el.emoMouth.classList.toggle("is-open");
    } else if (msg.type === "settings" && msg.settings) {
      applyIdentity(msg.settings);
      renderFeed();
    } else if (msg.type === "turn" || msg.type === "turn_updated") {
      if (msg.turn) {
        upsertTurn(msg.turn);
        fetchSessions();
      }
    } else if (msg.type === "turn_deleted") {
      state.turns = state.turns.filter((t) => t.id !== msg.id);
      state.total = Math.max(0, state.total - 1);
      renderFeed();
      fetchSessions();
    } else if (msg.type === "memory_reset") {
      if (msg.owner_verified !== undefined) {
        applyOwnerVerified(msg.owner_verified);
      } else {
        applyOwnerVerified(false);
      }
      if (msg.session_id !== undefined && msg.session_id !== null) {
        state.liveSessionId = Number(msg.session_id);
        state.sessionId = state.liveSessionId;
        state.autoSessionApplied = true;
        el.activeSessionLabel.textContent = "New Chat";
        renderSessions();
        fetchTurns();
      }
      showToast("Fresh chat context started");
    } else if (msg.type === "owner_verified") {
      applyOwnerVerified(msg.owner_verified, msg.creator_name || "");
    } else if (msg.type === "persona" && msg.persona) {
      applyPersona(msg.persona, { notify: true });
      if (msg.owner_verified !== undefined && msg.persona.id === "pippo") {
        applyOwnerVerified(msg.owner_verified, msg.creator_name || "");
      }
    } else if (msg.type === "shutdown") {
      state.shuttingDown = true;
      clearInterval(state.pingTimer);
      applyStatus({ status: "OFFLINE", detail: "Server stopped — closing window" });
      try {
        socket.close();
      } catch (_err) {
        // Ignore close error during shutdown
      }
      setTimeout(() => {
        try {
          window.close();
        } catch (_err) {
          // Ignore if browser blocks script-closing normal tabs
        }
      }, 100);
    } else if (msg.type === "action" && msg.summary) {
      showToast(msg.summary);
    } else if (msg.type === "sleep") {
      applyOwnerVerified(Boolean(msg.owner_verified));
      applyStatus({ status: "OFFLINE", detail: "Sleeping (inactive)" });
      showToast("PIPPO went to sleep after inactivity");
    }
  });

  socket.addEventListener("close", () => {
    clearInterval(state.pingTimer);
    if (state.shuttingDown) {
      setWsBadge(false, "Stopped");
      return;
    }
    setWsBadge(false, "Reconnecting");
    setTimeout(() => {
      if (state.ws === socket) connectWebSocket();
    }, state.reconnectDelay);
    state.reconnectDelay = Math.min(5000, state.reconnectDelay + 1000);
  });
}

async function sendPromptText(prompt) {
  const clean = prompt.trim();
  if (!clean) return;

  el.promptInput.disabled = true;
  el.sendBtn.disabled = true;
  el.sendBtn.textContent = "Thinking...";

  try {
    const res = await fetch(apiUrl("/api/ask"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt: clean, speak: el.speakCheckbox.checked }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Request failed");
    el.promptInput.value = "";
    if (data.turn) {
      upsertTurn(data.turn);
      fetchSessions();
    }
  } catch (err) {
    showToast(err.message || "Failed to reach PIPPO");
  } finally {
    el.promptInput.disabled = false;
    el.sendBtn.disabled = false;
    el.sendBtn.textContent = "Send";
    el.promptInput.focus();
  }
}

el.composer.addEventListener("submit", async (e) => {
  e.preventDefault();
  await sendPromptText(el.promptInput.value);
});

async function toggleBrowserMic() {
  if (state.isRecording && state.mediaRecorder) {
    state.mediaRecorder.stop();
    return;
  }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    showToast("Microphone recording unsupported in this browser");
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    state.micChunks = [];
    const recorder = new MediaRecorder(stream);
    state.mediaRecorder = recorder;
    state.isRecording = true;
    el.micBtn.classList.add("is-recording");
    el.micBtn.title = "Click again to send recording";
    applyStatus({ status: "LISTENING", detail: "Listening from laptop mic..." });

    recorder.addEventListener("dataavailable", (evt) => {
      if (evt.data && evt.data.size > 0) state.micChunks.push(evt.data);
    });

    recorder.addEventListener("stop", async () => {
      state.isRecording = false;
      el.micBtn.classList.remove("is-recording");
      el.micBtn.title = "Click to speak from laptop mic";
      stream.getTracks().forEach((t) => t.stop());

      const blob = new Blob(state.micChunks, { type: recorder.mimeType || "audio/webm" });
      if (blob.size < 256) {
        applyStatus({ status: "READY", detail: "Recording too short" });
        return;
      }
      el.sendBtn.disabled = true;
      el.sendBtn.textContent = "Listening...";
      try {
        const res = await fetch(
          apiUrl(`/api/voice?speak=${el.speakCheckbox.checked ? "true" : "false"}`),
          {
            method: "POST",
            headers: { "X-Audio-Filename": "desktop.webm" },
            body: blob,
          }
        );
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Voice request failed");
        if (data.turn) {
          upsertTurn(data.turn);
          fetchSessions();
        }
      } catch (err) {
        showToast(err.message || "Could not process voice");
      } finally {
        el.sendBtn.disabled = false;
        el.sendBtn.textContent = "Send";
      }
    });

    recorder.start();
    showToast("Listening... click 🎤 again to send");
  } catch (err) {
    state.isRecording = false;
    el.micBtn.classList.remove("is-recording");
    showToast(err.message || "Microphone access denied");
  }
}

el.micBtn.addEventListener("click", toggleBrowserMic);

let searchTimer = null;
el.searchInput.addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.query = el.searchInput.value.trim();
    fetchTurns();
  }, 220);
});

for (const pill of el.filterPills) {
  pill.addEventListener("click", () => {
    for (const p of el.filterPills) p.classList.remove("is-active");
    pill.classList.add("is-active");
    state.filter = pill.dataset.filter || "all";
    fetchTurns();
  });
}

for (const chip of el.themeChips) {
  chip.addEventListener("click", () => {
    applyTheme(chip.dataset.themeChoice || "cyber", { persist: true });
    showToast(`Theme: ${chip.textContent}`);
  });
}

for (const chip of el.personaChips) {
  chip.addEventListener("click", () => {
    const targetId = chip.dataset.personaChoice || "pippo";
    selectPersona(targetId);
  });
}

for (const tab of el.viewTabs) {
  tab.addEventListener("click", () => switchView(tab.dataset.view || "assistant"));
}

if (el.webLaunchForm) {
  el.webLaunchForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const target = el.webTargetInput.value.trim();
    const kind = el.webKindSelect.value || "url";
    if (!target) return;
    await launchWebsite(target, kind);
    el.webTargetInput.value = "";
  });
}

for (const btn of el.mediaKeyBtns) {
  btn.addEventListener("click", () => {
    if (btn.dataset.mediaAction) sendMediaKey(btn.dataset.mediaAction);
  });
}

el.newChatBtn.addEventListener("click", async () => {
  try {
    const res = await fetch(apiUrl("/api/chat/reset"), { method: "POST" });
    if (!res.ok) throw new Error();
    const data = await res.json();
    if (data.session_id !== undefined && data.session_id !== null) {
      state.liveSessionId = Number(data.session_id);
      state.sessionId = state.liveSessionId;
    } else {
      state.sessionId = null;
    }
    state.autoSessionApplied = true;
    el.activeSessionLabel.textContent = "New Chat";
    switchView("assistant");
    renderSessions();
    fetchTurns();
    showToast("Started a fresh chat");
  } catch {
    showToast("Could not reset context");
  }
});

if (el.sidebarToggleBtn) {
  el.sidebarToggleBtn.addEventListener("click", () => applySidebar(!state.sidebarOpen));
}
if (el.sidebarCollapseBtn) {
  el.sidebarCollapseBtn.addEventListener("click", () => applySidebar(false));
}

function triggerExport(fmt) {
  const params = new URLSearchParams({ format: fmt });
  if (state.query) params.set("q", state.query);
  if (state.filter === "starred") params.set("starred", "true");
  window.open(apiUrl(`/api/export?${params.toString()}`), "_blank");
}

el.exportJsonBtn.addEventListener("click", () => triggerExport("json"));
el.exportCsvBtn.addEventListener("click", () => triggerExport("csv"));

el.toggleIdentityBtn.addEventListener("click", async () => {
  const willOpen = el.identityForm.classList.contains("hidden");
  if (willOpen) {
    try {
      const res = await fetch(apiUrl("/api/settings"));
      if (res.ok) applyIdentity(await res.json());
    } catch {
      /* fallback */
    }
    el.idBotName.value = state.identity.bot_name || state.botName;
    el.idFullName.value = state.identity.bot_full_name || "";
    el.idUserTitle.value = state.identity.user_title || state.userTitle;
    el.idCreator.value = state.identity.creator_name || "";
    el.idPersona.value = state.identity.bot_personality || "";
  }
  el.identityForm.classList.toggle("hidden");
});

el.identityCancelBtn.addEventListener("click", () => {
  el.identityForm.classList.add("hidden");
});

el.identityForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const res = await fetch(apiUrl("/api/settings"), {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        bot_name: el.idBotName.value.trim(),
        bot_full_name: el.idFullName.value.trim(),
        user_title: el.idUserTitle.value.trim(),
        creator_name: el.idCreator.value.trim(),
        bot_personality: el.idPersona.value.trim(),
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Save failed");
    applyIdentity(data.settings);
    renderFeed();
    el.identityForm.classList.add("hidden");
    showToast(`Identity saved (${data.settings.bot_name})`);
  } catch (err) {
    showToast(err.message || "Could not save identity");
  }
});

el.toggleHostBtn.addEventListener("click", () => {
  el.hostForm.classList.toggle("hidden");
});

el.hostForm.addEventListener("submit", (e) => {
  e.preventDefault();
  const next = el.hostInput.value.trim().replace(/\/+$/, "");
  state.baseUrl = next;
  if (next) localStorage.setItem(STORAGE_KEY, next);
  else localStorage.removeItem(STORAGE_KEY);
  updateHostUi();
  el.hostForm.classList.add("hidden");
  fetchStatus();
  fetchApps();
  fetchSessions();
  fetchTurns();
  connectWebSocket();
  showToast(next ? `Connected to ${next}` : "Switched to local server");
});

el.hostResetBtn.addEventListener("click", () => {
  state.baseUrl = "";
  localStorage.removeItem(STORAGE_KEY);
  updateHostUi();
  el.hostForm.classList.add("hidden");
  fetchStatus();
  fetchApps();
  fetchSessions();
  fetchTurns();
  connectWebSocket();
  showToast("Switched to local server");
});

async function init() {
  state.baseUrl = localStorage.getItem(STORAGE_KEY) || "";
  const savedTheme = localStorage.getItem(THEME_KEY) || "cyber";
  state.manualTheme = MANUAL_THEMES.has(savedTheme) ? savedTheme : "cyber";
  applyTheme(state.manualTheme, { persist: false });
  applyOwnerVerified(false);
  const savedSidebar = localStorage.getItem(SIDEBAR_KEY);
  applySidebar(savedSidebar === null ? true : savedSidebar === "1");
  switchView("assistant");
  updateHostUi();
  await fetchStatus();
  fetchApps();
  fetchSessions();
  fetchTurns();
  connectWebSocket();
}

init();
