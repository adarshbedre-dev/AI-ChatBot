const STORAGE_KEY = "emo_bot_server_url";

const state = {
  baseUrl: "",
  botName: "PIPPO",
  userTitle: "Master",
  identity: {},
  filter: "all",
  query: "",
  turns: [],
  total: 0,
  editingId: null,
  ws: null,
  reconnectDelay: 1000,
  pingTimer: null,
};

const el = {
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
  turnCount: document.getElementById("turn-count"),
  feed: document.getElementById("feed"),
  composer: document.getElementById("composer"),
  promptInput: document.getElementById("prompt-input"),
  speakCheckbox: document.getElementById("speak-checkbox"),
  sendBtn: document.getElementById("send-btn"),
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
  el.promptInput.placeholder = `Ask ${state.botName} anything...`;
  if (data.bot_full_name) {
    el.brandTitle.title = data.bot_full_name;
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
}

function formatTime(iso) {
  if (!iso) return "";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function matchesCurrentFilter(turn) {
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

function renderFeed() {
  el.feed.innerHTML = "";
  el.turnCount.textContent = String(state.total);

  if (!state.turns.length) {
    const empty = createEl(
      "div",
      "empty-state",
      state.query || state.filter !== "all"
        ? "No matching transcripts found."
        : `No conversations yet. Hold D2 on your Arduino or ask ${state.botName} below.`
    );
    el.feed.appendChild(empty);
    return;
  }

  for (const turn of state.turns) {
    const card = createEl("article", `turn-card${turn.starred ? " is-starred" : ""}`);

    const userRow = createEl("div", "turn-user");
    userRow.appendChild(createEl("span", "turn-tag-role", state.userTitle || "You"));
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
      tagsInput.placeholder = "Tags (comma-separated, e.g. pi3, wifi)";
      tagsInput.value = turn.tags || "";

      const noteInput = document.createElement("input");
      noteInput.type = "text";
      noteInput.placeholder = "Reference note...";
      noteInput.value = turn.note || "";

      const editActions = createEl("div", "edit-actions");
      const cancelBtn = createEl("button", "btn btn-ghost btn-sm", "Cancel");
      cancelBtn.type = "button";
      cancelBtn.addEventListener("click", () => {
        state.editingId = null;
        renderFeed();
      });

      const saveBtn = createEl("button", "btn btn-primary btn-sm", "Save");
      saveBtn.type = "submit";
      editActions.append(cancelBtn, saveBtn);
      editForm.append(tagsInput, noteInput, editActions);

      editForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        await saveTurnMeta(turn.id, tagsInput.value, noteInput.value);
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

async function fetchTurns() {
  const params = new URLSearchParams({ limit: "60" });
  if (state.query) params.set("q", state.query);
  if (state.filter === "starred") params.set("starred", "true");
  if (state.filter === "voice" || state.filter === "desktop") {
    params.set("source", state.filter);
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
      if (msg.turn) upsertTurn(msg.turn);
    } else if (msg.type === "turn_deleted") {
      state.turns = state.turns.filter((t) => t.id !== msg.id);
      state.total = Math.max(0, state.total - 1);
      renderFeed();
    } else if (msg.type === "memory_reset") {
      showToast("Fresh chat context started");
    } else if (msg.type === "sleep") {
      applyStatus({ status: "OFFLINE", detail: "Sleeping (inactive)" });
      showToast("PIPPO went to sleep after inactivity");
    }
  });

  socket.addEventListener("close", () => {
    clearInterval(state.pingTimer);
    setWsBadge(false, "Reconnecting");
    setTimeout(() => {
      if (state.ws === socket) connectWebSocket();
    }, state.reconnectDelay);
    state.reconnectDelay = Math.min(5000, state.reconnectDelay + 1000);
  });
}

el.composer.addEventListener("submit", async (e) => {
  e.preventDefault();
  const prompt = el.promptInput.value.trim();
  if (!prompt) return;

  el.promptInput.disabled = true;
  el.sendBtn.disabled = true;
  el.sendBtn.textContent = "Thinking...";

  try {
    const res = await fetch(apiUrl("/api/ask"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt, speak: el.speakCheckbox.checked }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Request failed");
    el.promptInput.value = "";
    if (data.turn) upsertTurn(data.turn);
  } catch (err) {
    showToast(err.message || "Failed to reach Emo");
  } finally {
    el.promptInput.disabled = false;
    el.sendBtn.disabled = false;
    el.sendBtn.textContent = "Send";
    el.promptInput.focus();
  }
});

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

el.newChatBtn.addEventListener("click", async () => {
  try {
    const res = await fetch(apiUrl("/api/chat/reset"), { method: "POST" });
    if (!res.ok) throw new Error();
    showToast("Fresh chat context ready (DB logs preserved)");
  } catch {
    showToast("Could not reset context");
  }
});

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
      /* fallback to current state */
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
  fetchTurns();
  connectWebSocket();
  showToast("Switched to local server");
});

function init() {
  state.baseUrl = localStorage.getItem(STORAGE_KEY) || "";
  updateHostUi();
  fetchStatus();
  fetchTurns();
  connectWebSocket();
}

init();
