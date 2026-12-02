const STORAGE_KEY = "emo_bot_server_url";
const THEME_KEY = "pippo_ui_theme";
const VALID_THEMES = new Set(["cyber", "spotify", "sunset", "sakura", "paper"]);

const state = {
  baseUrl: "",
  theme: "cyber",
  botName: "PIPPO",
  userTitle: "Master",
  identity: {},
  filter: "all",
  query: "",
  sessionId: null,
  sessions: [],
  turns: [],
  total: 0,
  editingId: null,
  ws: null,
  reconnectDelay: 1000,
  pingTimer: null,
  mediaRecorder: null,
  micChunks: [],
  isRecording: false,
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
  nowPlayingCard: document.getElementById("now-playing-card"),
  npPoster: document.getElementById("np-poster"),
  npPosterFallback: document.getElementById("np-poster-fallback"),
  npBadge: document.getElementById("np-badge"),
  npSong: document.getElementById("np-song"),
  npSinger: document.getElementById("np-singer"),
  npPrevBtn: document.getElementById("np-prev-btn"),
  npToggleBtn: document.getElementById("np-toggle-btn"),
  npNextBtn: document.getElementById("np-next-btn"),
  npOpenBtn: document.getElementById("np-open-btn"),
  spotifyPlayForm: document.getElementById("spotify-play-form"),
  spotifyQueryInput: document.getElementById("spotify-query-input"),
  spotifyPlayBtn: document.getElementById("spotify-play-btn"),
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
  turnCount: document.getElementById("turn-count"),
  feed: document.getElementById("feed"),
  composer: document.getElementById("composer"),
  micBtn: document.getElementById("mic-btn"),
  promptInput: document.getElementById("prompt-input"),
  speakCheckbox: document.getElementById("speak-checkbox"),
  sendBtn: document.getElementById("send-btn"),
  themeChips: Array.from(document.querySelectorAll(".theme-chip")),
  quickChips: Array.from(document.querySelectorAll(".quick-chip")),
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

function applyTheme(name) {
  const chosen = VALID_THEMES.has(name) ? name : "cyber";
  state.theme = chosen;
  document.documentElement.setAttribute("data-theme", chosen);
  localStorage.setItem(THEME_KEY, chosen);
  for (const chip of el.themeChips) {
    chip.classList.toggle("is-active", chip.dataset.themeChoice === chosen);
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

function isSafeImageUrl(url) {
  if (typeof url !== "string") return false;
  const trimmed = url.trim();
  return (
    trimmed.startsWith("https://") ||
    trimmed.startsWith("http://") ||
    trimmed.startsWith("data:image/")
  );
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

function applyNowPlaying(np) {
  if (!np || !el.nowPlayingCard) return;
  const status = String(np.status || "closed").toLowerCase();
  const song = String(np.song || "").trim();
  const singer = String(np.singer || "").trim();
  const isPlaying = status === "playing";
  const pausedByPippo = Boolean(np.paused_by_pippo);

  el.nowPlayingCard.classList.toggle("is-playing", isPlaying);

  if (pausedByPippo) {
    el.npBadge.textContent = "Paused by PIPPO";
  } else if (isPlaying) {
    el.npBadge.textContent = "Playing on Spotify";
  } else if (status === "paused" && song) {
    el.npBadge.textContent = "Spotify Paused";
  } else {
    el.npBadge.textContent = "Spotify Idle";
  }

  el.npSong.textContent = song || "Nothing playing";
  el.npSinger.textContent = singer || (song ? "Spotify" : "Ask PIPPO or search a song below");
  el.npToggleBtn.textContent = isPlaying ? "⏸" : "▶";

  if (isSafeImageUrl(np.poster_url)) {
    if (el.npPoster.src !== np.poster_url) {
      el.npPoster.src = np.poster_url;
    }
    el.npPoster.classList.remove("hidden");
    el.npPosterFallback.classList.add("hidden");
  } else {
    el.npPoster.removeAttribute("src");
    el.npPoster.classList.add("hidden");
    el.npPosterFallback.classList.remove("hidden");
  }

  const curFaceState = el.emoOled.dataset.state || "offline";
  if (isPlaying && song && ["ready", "music", "offline"].includes(curFaceState)) {
    el.emoOled.dataset.state = "music";
    el.statePill.textContent = "MUSIC";
    el.stateDetail.textContent = singer ? `${song} - ${singer}` : song;
  } else if (!isPlaying && curFaceState === "music") {
    el.emoOled.dataset.state = "ready";
    el.statePill.textContent = "READY";
    el.stateDetail.textContent = "Hold button to speak";
  }
}

function applyStatus(payload) {
  const raw = String(payload.status || "OFFLINE").toUpperCase();
  const mapped = ["READY", "LISTENING", "THINKING", "SPEAKING", "MUSIC", "ERROR", "OFFLINE"].includes(raw)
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
  if (payload.now_playing) {
    applyNowPlaying(payload.now_playing);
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

function renderSessions() {
  if (!el.sessionsList) return;
  el.sessionsList.innerHTML = "";

  const allBtn = createEl("button", `session-item${state.sessionId === null ? " is-active" : ""}`);
  allBtn.type = "button";
  allBtn.appendChild(createEl("div", "session-item-title", "All Conversations"));
  allBtn.appendChild(createEl("div", "session-item-meta", `${state.sessions.length} sessions`));
  allBtn.addEventListener("click", () => {
    state.sessionId = null;
    el.activeSessionLabel.textContent = "All Conversations";
    renderSessions();
    fetchTurns();
  });
  el.sessionsList.appendChild(allBtn);

  for (const sess of state.sessions) {
    const isActive = state.sessionId !== null && Number(state.sessionId) === Number(sess.id);
    const btn = createEl("button", `session-item${isActive ? " is-active" : ""}`);
    btn.type = "button";
    const title = sess.preview ? String(sess.preview) : `Session #${sess.id}`;
    btn.appendChild(createEl("div", "session-item-title", title));

    const meta = createEl("div", "session-item-meta");
    meta.appendChild(createEl("span", "", `${sess.turn_count || 0} msgs`));
    meta.appendChild(createEl("span", "", formatTime(sess.last_turn_at || sess.started_at)));
    btn.appendChild(meta);

    btn.addEventListener("click", () => {
      state.sessionId = sess.id;
      el.activeSessionLabel.textContent = title.length > 36 ? `${title.slice(0, 36)}...` : title;
      renderSessions();
      fetchTurns();
    });
    el.sessionsList.appendChild(btn);
  }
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

async function fetchNowPlaying() {
  try {
    const res = await fetch(apiUrl("/api/spotify/now-playing"));
    if (!res.ok) return;
    const data = await res.json();
    if (data.now_playing) applyNowPlaying(data.now_playing);
  } catch {
    /* ignore until server reachable */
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
      showToast("Fresh chat context started");
    } else if (msg.type === "now_playing" && msg.now_playing) {
      applyNowPlaying(msg.now_playing);
    } else if (msg.type === "action" && msg.summary) {
      showToast(msg.summary);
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
    applyTheme(chip.dataset.themeChoice || "cyber");
    showToast(`Theme: ${chip.textContent}`);
  });
}

for (const chip of el.quickChips) {
  chip.addEventListener("click", () => {
    if (chip.dataset.spotify) {
      sendSpotifyControl(chip.dataset.spotify);
    } else if (chip.dataset.prompt) {
      sendPromptText(chip.dataset.prompt);
    }
  });
}

el.newChatBtn.addEventListener("click", async () => {
  try {
    const res = await fetch(apiUrl("/api/chat/reset"), { method: "POST" });
    if (!res.ok) throw new Error();
    state.sessionId = null;
    el.activeSessionLabel.textContent = "All Conversations";
    renderSessions();
    fetchTurns();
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
  fetchNowPlaying();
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
  fetchNowPlaying();
  fetchSessions();
  fetchTurns();
  connectWebSocket();
  showToast("Switched to local server");
});

async function sendSpotifyControl(action) {
  try {
    const res = await fetch(apiUrl("/api/spotify/control"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Spotify control failed");
    if (data.now_playing) applyNowPlaying(data.now_playing);
    if (data.summary) showToast(data.summary);
  } catch (err) {
    showToast(err.message || "Could not control Spotify");
  }
}

el.spotifyPlayForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const query = el.spotifyQueryInput.value.trim();
  if (!query) return;
  el.spotifyPlayBtn.disabled = true;
  el.spotifyPlayBtn.textContent = "...";
  try {
    const res = await fetch(apiUrl("/api/spotify/play"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Could not play song");
    if (data.now_playing) applyNowPlaying(data.now_playing);
    if (data.summary) showToast(data.summary);
    el.spotifyQueryInput.value = "";
  } catch (err) {
    showToast(err.message || "Could not play song");
  } finally {
    el.spotifyPlayBtn.disabled = false;
    el.spotifyPlayBtn.textContent = "Play";
  }
});

el.npPrevBtn.addEventListener("click", () => sendSpotifyControl("previous"));
el.npToggleBtn.addEventListener("click", () => sendSpotifyControl("play_pause"));
el.npNextBtn.addEventListener("click", () => sendSpotifyControl("next"));
el.npOpenBtn.addEventListener("click", () => sendSpotifyControl("open"));

function init() {
  state.baseUrl = localStorage.getItem(STORAGE_KEY) || "";
  applyTheme(localStorage.getItem(THEME_KEY) || "cyber");
  updateHostUi();
  fetchStatus();
  fetchNowPlaying();
  fetchSessions();
  fetchTurns();
  connectWebSocket();
}

init();
