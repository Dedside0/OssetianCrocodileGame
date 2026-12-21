(() => {
  "use strict";
  const msg = window.CROC_MESSAGES;
  const byId = (id) => document.getElementById(id);
  const screens = [...document.querySelectorAll("[data-screen]")];
  const table = byId("table"), nameField = byId("player-name"), codeField = byId("room-code-input");
  const notice = byId("notice"), rules = byId("rules");
  const tokenKey = "rudz.game.crocodile.name.v1";
  const colors = ["#c3dabc","#f3dba2","#dccce9","#c0dce2","#f0c7b3","#c7d7a0"];
  const topicsUrl = document.body.dataset.topicsUrl || "/api/topics";
  let screen = "home", socket = null, online = false;
  let playerId = null, room = null, pending = null;
  let topics = null, fetching = null, selectedTopic = null, bannerKind = "";

  function icon(name) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg"), use = document.createElementNS(ns, "use");
    svg.setAttribute("class", "icon"); svg.setAttribute("aria-hidden", "true");
    use.setAttribute("href", document.body.dataset.icons + "#" + name);
    svg.append(use); return svg;
  }
  function say(message = "", kind = "") {
    notice.textContent = message; notice.hidden = !message; bannerKind = kind;
  }
  function show(next, focus = true) {
    screen = next; table.dataset.view = next;
    screens.forEach((panel) => { panel.hidden = panel.dataset.screen !== next; });
    if (focus) {
      const target = next === "join" ? codeField : byId(next + "-title");
      target?.focus({preventScroll:true});
      const rect = target?.getBoundingClientRect();
      if (rect && (rect.top < 4 || rect.bottom > window.innerHeight - 4)) {
        target.scrollIntoView({block:"nearest"});
      }
    }
    syncButtons();
  }
  function syncButtons() {
    const locked = Boolean(pending);
    byId("create-submit").disabled = !online || locked || !selectedTopic || screen !== "create";
    byId("join-submit").disabled = !online || locked;
    byId("leave-room").disabled = !online || locked;
    document.querySelectorAll("[data-back]").forEach((b) => { b.disabled = locked; });
    byId("topics").disabled = locked;
    const status = byId("action-status");
    if (status) {
      status.hidden = !locked;
      status.textContent = msg.busy?.[pending?.event] || "";
    }
    document.querySelector(".room-card").setAttribute("aria-busy", String(locked));
  }
  function setConnection(status, label) {
    online = status === "online";
    byId("connection").classList.toggle("online", online);
    byId("connection").querySelector("span").textContent = label;
    syncButtons();
  }
  const portalKey = "rudz.game.crocodile.portal.v1";
  let portalTicket = document.body.dataset.portalTicket || "";
  if (portalTicket) {
    // Replace the portal query string, but retain the launch across a refresh of this tab.
    try { sessionStorage.setItem(portalKey, portalTicket); } catch { /* still works until reload */ }
    history.replaceState(null, "", document.body.dataset.gameHome);
    delete document.body.dataset.portalTicket;
  } else {
    try { portalTicket = sessionStorage.getItem(portalKey) || ""; } catch { /* ordinary guest */ }
  }
  function showPortal(profile) {
    const hint = byId("name-hint");
    const wasPortalName = nameField.readOnly;
    nameField.readOnly = profile.state === "player";
    if (nameField.readOnly) {
      nameField.value = [...profile.name].slice(0, 32).join("");
      nameField.title = profile.name;
      hint.textContent = "Баллы на Рудзынге: " + profile.points;
    } else {
      if (wasPortalName) nameField.value = "";
      nameField.removeAttribute("title");
      hint.textContent = profile.state === "guest" ? "Гость · без рейтинга"
        : profile.state === "expired" ? "Сессия истекла. Для рейтинга войди через портал."
        : "Портал недоступен. Можно играть без рейтинга.";
    }
  }
  function rememberName() {
    if (nameField.readOnly) return;
    try { localStorage.setItem(tokenKey, nameField.value.trim()); } catch { /* Private browsing can disable storage. */ }
  }
  function validName() {
    const name = nameField.value.trim();
    if (!name || [...name].length > 32 || /[\u0000-\u001f\u007f]/.test(name)) {
      say(msg.invalidName); nameField.setAttribute("aria-invalid", "true"); nameField.focus(); return false;
    }
    nameField.value = name; nameField.removeAttribute("aria-invalid"); rememberName(); return true;
  }
  function selectTopic(id) {
    selectedTopic = id; syncButtons();
  }
  function renderTopics() {
    const cards = byId("topic-cards"); cards.replaceChildren();
    selectedTopic = topics.some((t) => t.id === selectedTopic) ? selectedTopic : topics[0]?.id || null;
    for (const topic of topics) {
      const label = document.createElement("label"); label.className = "topic-card";
      const art = document.createElement("span"); art.className = "topic-art";
      art.append(icon(topic.id === "animals" ? "paw" : topic.id === "objects" ? "cube" : "tag"));
      const name = document.createElement("strong"); name.textContent = topic.name;
      const radio = document.createElement("input"); radio.type = "radio"; radio.name = "topic";
      radio.value = topic.id; radio.checked = topic.id === selectedTopic;
      radio.addEventListener("change", () => { if (radio.checked) selectTopic(topic.id); });
      label.append(art, name, radio); cards.append(label);
    }
    byId("topic-info").textContent = topics.length ? "" : msg.empty;
    byId("topic-retry").hidden = topics.length > 0;
    syncButtons();
  }
  async function loadTopics() {
    if (topics?.length) { renderTopics(); return; }
    if (fetching) return fetching;
    byId("topic-info").textContent = msg.loading; byId("topic-retry").hidden = true;
    fetching = (async () => {
      try {
        const res = await fetch(topicsUrl, {headers:{Accept:"application/json"}});
        if (!res.ok) throw Error();
        const data = await res.json();
        if (!Array.isArray(data) || data.some((t) => !t || typeof t.id !== "string" || typeof t.name !== "string")) throw Error();
        topics = data; renderTopics();
        if (screen === "lobby") renderRoom();
      } catch {
        topics = null; selectedTopic = null; byId("topic-info").textContent = msg.topicsError;
        byId("topic-retry").hidden = false; syncButtons();
      } finally { fetching = null; }
    })();
    return fetching;
  }
  function avatarColor(key) {
    let h = 0;
    for (const c of key) h = (h * 31 + c.codePointAt(0)) >>> 0;
    return colors[h % colors.length];
  }
  function renderRoom() {
    if (!room || !playerId) return;
    const players = room.players;
    byId("lobby-code").textContent = room.code;
    byId("lobby-topic").textContent = msg.theme + (topics?.find((t) => t.id === room.topic)?.name || room.topic);
    byId("player-count").textContent = players.length + " / " + room.maxPlayers;
    const list = byId("player-list"); list.replaceChildren();
    for (const person of players) {
      const row = document.createElement("li"); row.className = "player-row";
      const avatar = document.createElement("span"); avatar.className = "avatar"; avatar.setAttribute("aria-hidden","true");
      avatar.style.setProperty("--avatar", avatarColor(person.id));
      avatar.textContent = [...person.name.trim()][0]?.toLocaleUpperCase() || "•";
      const name = document.createElement("span"); name.className = "player-name"; name.textContent = person.name;
      row.append(avatar, name);
      if (person.id === playerId) { const you = document.createElement("small"); you.className = "self-mark"; you.textContent = msg.you; row.append(you); }
      if (person.id === room.hostId) {
        const crown = document.createElement("span"); crown.className = "host-mark";
        crown.append(icon("crown"), document.createTextNode(msg.host)); row.append(crown);
      }
      list.append(row);
    }
    byId("start-game").hidden = room.hostId !== playerId;
    byId("start-game").disabled = true; // A3 isn't implemented; never send start_game.
    byId("lobby-wait").textContent = players.length < 3 ? msg.fewer + " " + msg.notReady : msg.ready;
  }
  function clearPending() {
    if (pending) clearTimeout(pending.timer);
    pending = null; syncButtons();
  }
  function resetRoom() { clearPending(); playerId = null; room = null; byId("copy-status").textContent = ""; }
  function enterIfReady() {
    if (!room || !playerId || !room.players.some((p) => p.id === playerId)) return;
    clearPending(); say(); if (screen !== "lobby") show("lobby"); renderRoom();
  }
  function recoverTimeout(req) {
    if (pending !== req) return;
    // An ACK may have been lost after the mutation succeeded. Close this connection
    // so the server can release its room before a new attempt.
    resetRoom(); show("home"); socket.disconnect(); socket.connect(); say(msg.timeout);
  }
  function request(event, data) {
    if (pending) return;
    if (!online || !socket?.connected) { say(msg.offlineAction); return; }
    say();
    const req = {event}; pending = req; syncButtons();
    req.timer = setTimeout(() => recoverTimeout(req), 10000);
    const done = (ack) => {
      if (pending !== req) return;
      if (!ack?.ok) {
        clearPending();
        if (event !== "leave_room") { playerId = null; room = null; }
        say(ack?.message || msg.errors[ack?.code] || notice.textContent || msg.failure); return;
      }
      if (event === "leave_room") { resetRoom(); say(); show("home"); return; }
      if (typeof ack.playerId !== "string" || !ack.playerId) { recoverTimeout(req); return; }
      playerId = ack.playerId; enterIfReady();
    };
    if (data === undefined) socket.emit(event, done);
    else socket.emit(event, data, done);
  }
  function attachSocket() {
    if (typeof window.io !== "function") { setConnection("offline", msg.offline); say(msg.noClient); return; }
    socket = window.io("/", {auth: portalTicket ? {portalSession: portalTicket} : {}});
    socket.on("portal_state", showPortal);
    socket.on("connect", () => { setConnection("online", msg.online); if (bannerKind === "network") say(); });
    socket.on("connect_error", () => { setConnection("offline", msg.connecting); if (!notice.textContent || bannerKind === "network") say(msg.connectionError, "network"); });
    socket.on("disconnect", () => {
      const interrupted = Boolean(room || playerId || pending || screen === "lobby");
      setConnection("offline", msg.connecting); resetRoom();
      if (interrupted) { show("home"); say(msg.disconnected); }
    });
    socket.on("room_error", (e) => { if (pending) say(e?.message || msg.errors[e?.code] || msg.failure); });
    socket.on("room_state", (s) => {
      if (!s || typeof s.code !== "string" || !Array.isArray(s.players)) return;
      if (room && room.code !== s.code) return;
      if (!pending && !playerId) return;
      if (pending?.event === "leave_room") return;
      room = s;
      if (screen === "lobby") renderRoom(); else enterIfReady();
    });
    if (socket.connected) setConnection("online", msg.online);
  }
  function open(next) {
    if (!validName()) return;
    say(); show(next); if (next === "create" || next === "join") void loadTopics();
  }
  try { nameField.value = localStorage.getItem(tokenKey) || ""; } catch { /* Storage is optional. */ }
  nameField.addEventListener("input", () => { nameField.removeAttribute("aria-invalid"); rememberName(); if (bannerKind !== "network") say(); });
  byId("home-form").addEventListener("submit", (e) => { e.preventDefault(); open("create"); });
  byId("open-join").addEventListener("click", () => open("join"));
  document.querySelectorAll("[data-back]").forEach((b) => b.addEventListener("click", () => { if (!pending) { say(); show("home"); } }));
  byId("topic-retry").addEventListener("click", () => void loadTopics());
  byId("create-form").addEventListener("submit", (e) => {
    e.preventDefault(); if (!selectedTopic) return; request("create_room", {name:nameField.value.trim(), topic:selectedTopic});
  });
  codeField.addEventListener("input", () => {
    const value = codeField.value.replace(/[a-z]/g, (c) => c.toUpperCase());
    if (codeField.value !== value) codeField.value = value;
    codeField.removeAttribute("aria-invalid"); if (bannerKind !== "network") say();
  });
  byId("join-form").addEventListener("submit", (e) => {
    e.preventDefault(); const code = codeField.value.trim();
    if (!/^[A-Z]{4}$/.test(code)) { say(msg.invalidCode); codeField.setAttribute("aria-invalid","true"); codeField.focus(); return; }
    request("join_room",{name:nameField.value.trim(), code});
  });
  byId("leave-room").addEventListener("click", () => request("leave_room"));
  byId("copy-code").addEventListener("click", async () => {
    const code = room?.code; if (!code) return; let ok = false;
    try { await navigator.clipboard.writeText(code); ok = true; } catch {
      const range = document.createRange(), sel = window.getSelection();
      range.selectNodeContents(byId("lobby-code")); sel?.removeAllRanges(); sel?.addRange(range);
      try { ok = document.execCommand("copy"); } catch { /* Selection remains for manual copy. */ }
      if (ok) sel?.removeAllRanges();
    }
    if (room?.code === code) byId("copy-status").textContent = ok ? msg.copied : msg.copyManually + code;
  });
  byId("open-rules").addEventListener("click", () => rules.showModal());
  byId("close-rules").addEventListener("click", () => rules.close());
  rules.addEventListener("click", (e) => { if (e.target === rules) rules.close(); });
  syncButtons(); attachSocket();
})();
