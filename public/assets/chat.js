/* Evera chat client. Talks to the FastAPI backend at /api. */
(() => {
"use strict";
const $ = id => document.getElementById(id);
const app = $("app"), inner = $("inner"), thread = $("thread"), input = $("input"), sendBtn = $("send");

const AGENTS = {
  orchestrator: { name: "Orchestrator", img: "orchestrator", c: "#C9A35C" },
  home_services: { name: "Home Services", img: "home", c: "#E3A6B4" },
  health: { name: "Health", img: "health", c: "#8EC5F0" },
  support: { name: "Policy & Support", img: "policy", c: "#B7A2E3" },
  payment: { name: "Payment", img: "payment", c: "#9FD3C4" },
  guardrail: { name: "Safety guard", img: "orchestrator", c: "#F2C94C" },
};
const STATUS = ["Understanding your message", "Checking providers and slots", "Preparing your answer"];
const AREAS_FALLBACK = ["Clifton","DHA","FB Area","Gulistan-e-Johar","Gulshan-e-Iqbal","Korangi","Lyari","Malir","Nazimabad","North Nazimabad","PECHS","Saddar"];

const S = {
  token: localStorage.getItem("evera_token"),
  user: null, session: null, sessions: [], area: localStorage.getItem("evera_area"),
  areas: AREAS_FALLBACK, busy: false, tab: "login",
};

/* ---------------------------------------------------------------- helpers */
function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k != null && k !== false) n.append(k.nodeType ? k : document.createTextNode(String(k)));
  return n;
}
const pkr = n => "PKR " + Number(n || 0).toLocaleString("en-PK");
function toast(msg) { const t = $("toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove("show"), 3400); }
function scrollDown() { requestAnimationFrame(() => { thread.scrollTop = thread.scrollHeight; }); }

async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json" };
  if (S.token) headers.Authorization = "Bearer " + S.token;
  let res;
  try { res = await fetch("/api" + path, { ...opts, headers, body: opts.body ? JSON.stringify(opts.body) : undefined }); }
  catch { throw new Error("You seem to be offline. Check your connection and try again."); }
  let data = {};
  try { data = await res.json(); } catch { /* empty body */ }
  if (res.status === 401 && !path.startsWith("/auth/")) { logout(true); throw new Error("Please sign in again."); }
  if (!res.ok) {
    const d = data.detail;
    throw new Error(typeof d === "string" ? d : Array.isArray(d) ? "Please check the details you entered." : "Something went wrong. Try again.");
  }
  return data;
}

/* ---------------------------------------------------------------- auth */
function openAuth(tab = "login") { setTab(tab); $("authModal").classList.add("open"); setTimeout(() => $(tab === "signup" ? "aName" : "aEmail").focus(), 50); }
function setTab(tab) {
  S.tab = tab;
  document.querySelectorAll(".tabs button").forEach(b => b.classList.toggle("on", b.dataset.tab === tab));
  $("nameWrap").hidden = tab !== "signup";
  $("authSubmit").textContent = tab === "signup" ? "Create account" : "Sign in";
  $("aPass").autocomplete = tab === "signup" ? "new-password" : "current-password";
  $("authErr").textContent = "";
}
document.querySelectorAll(".tabs button").forEach(b => b.onclick = () => setTab(b.dataset.tab));
$("authForm").onsubmit = async e => {
  e.preventDefault();
  const email = $("aEmail").value.trim(), password = $("aPass").value, name = $("aName").value.trim();
  const err = $("authErr");
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(email)) return err.textContent = "Enter a valid email address.";
  if (password.length < 8) return err.textContent = "Password needs at least 8 characters.";
  if (S.tab === "signup" && name.length < 2) return err.textContent = "Enter your name.";
  $("authSubmit").disabled = true;
  try {
    const data = await api("/auth/" + S.tab, { method: "POST", body: S.tab === "signup" ? { email, password, name } : { email, password } });
    await signedIn(data);
  } catch (ex) { err.textContent = ex.message; }
  finally { $("authSubmit").disabled = false; }
};
["aEmail", "aPass", "aName"].forEach(id => $(id).addEventListener("input", () => $("authErr").textContent = ""));
$("guestBtn").onclick = async () => {
  try { await signedIn(await api("/auth/guest", { method: "POST" })); } catch (ex) { $("authErr").textContent = ex.message; }
};
function setupGoogle(clientId) {
  if (!clientId || setupGoogle.done) return;
  setupGoogle.done = true;
  const sc = document.createElement("script");
  sc.src = "https://accounts.google.com/gsi/client"; sc.async = true;
  sc.onload = () => {
    try {
      google.accounts.id.initialize({ client_id: clientId, callback: async r => {
        try { await signedIn(await api("/auth/google", { method: "POST", body: { credential: r.credential } })); }
        catch (ex) { $("authErr").textContent = ex.message; }
      } });
      google.accounts.id.renderButton($("googleBtn"), { theme: "filled_black", size: "large", shape: "pill", text: "continue_with", width: 320 });
      $("googleWrap").hidden = false;
    } catch { /* Google script blocked: email sign-in still works */ }
  };
  document.head.append(sc);
}
async function signedIn(data) {
  S.token = data.token; localStorage.setItem("evera_token", data.token);
  $("authModal").classList.remove("open");
  await boot();
}
function logout(expired) {
  S.token = null; S.user = null; S.session = null;
  localStorage.removeItem("evera_token");
  closePanel(); renderWelcome(); $("list").replaceChildren();
  openAuth("login");
  if (expired) toast("Your session expired. Please sign in again.");
}

/* ---------------------------------------------------------------- profile */
async function loadMe() {
  const data = await api("/auth/me");
  S.user = data.user;
  const n = S.user.is_guest ? "Guest" : S.user.name;
  $("meName").textContent = n;
  $("meSub").textContent = S.user.is_guest ? "Guest · sign up to keep data" : S.user.email;
  $("meAvatar").textContent = n.split(/\s+/).map(w => w[0]).slice(0, 2).join("").toUpperCase();
  setWallet(data.wallet_balance);
  if (!S.area && S.user.area) setArea(S.user.area, "saved");
}
function setWallet(b) { $("walletText").textContent = pkr(b); }

/* ---------------------------------------------------------------- location */
function setArea(area, how) {
  S.area = area;
  if (area) localStorage.setItem("evera_area", area);
  $("locText").textContent = area ? area + (how === "gps" ? " · detected" : how === "approx" ? " · approx" : "") : "Choose area";
  $("locPill").classList.toggle("warn", !area);
}
async function detectLocation() {
  if (S.area) { setArea(S.area); return; }
  $("locText").textContent = "Detecting…";
  const gps = await new Promise(resolve => {
    if (!navigator.geolocation) return resolve(null);
    navigator.geolocation.getCurrentPosition(p => resolve(p.coords), () => resolve(null),
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 300000 });
  });
  try {
    if (S.area) return;
    if (gps) {
      const r = await api("/location/resolve", { method: "POST", body: { lat: gps.latitude, lon: gps.longitude } });
      if (r.area && !S.area) {
        if (gps.accuracy > 2500) { setArea(r.area, "approx"); toast(`Your location looks approximate. Nearest area: ${r.area}. Tap it to change.`); return; }
        return setArea(r.area, "gps");
      }
    }
    if (S.area) return;                                  // user already chose or told us an area
    const ip = await api("/location/ip");               // fallback when GPS is blocked or unavailable
    if (S.area) return;
    setArea(null);
    toast(ip.message || "Choose your area to see nearby providers.");
    if (!inner.querySelector(".msg")) areaPanel();
  } catch { setArea(null); }
}
function areaPanel() {
  panel("Your area", "Evera shows providers who serve this area. Location is never stored as coordinates.",
    el("div", { class: "areas" },
      el("button", { class: "btn sm solid", onclick: () => { localStorage.removeItem("evera_area"); S.area = null; closePanel(); detectLocation(); } }, "Detect my location"),
      ...S.areas.map(a => el("button", { class: "slot" + (a === S.area ? " pill on" : ""), onclick: () => { setArea(a); closePanel(); api("/auth/me", { method: "PATCH", body: { area: a } }).catch(() => {}); toast("Area set to " + a); } }, a))));
}
$("locPill").onclick = areaPanel;

/* ---------------------------------------------------------------- sessions */
async function loadSessions() {
  const data = await api("/sessions");
  S.sessions = data.sessions;
  renderList();
}
function renderList() {
  const q = $("search").value.trim().toLowerCase();
  const items = S.sessions.filter(s => !q || s.title.toLowerCase().includes(q));
  const list = $("list"); list.replaceChildren();
  if (!items.length) { list.append(el("div", { class: "empty-list", text: q ? "No chats match your search." : "Your chats will appear here." })); return; }
  const pinned = items.filter(s => s.pinned), rest = items.filter(s => !s.pinned);
  if (pinned.length) { list.append(el("div", { class: "group", text: "Pinned" })); pinned.forEach(s => list.append(row(s))); }
  if (rest.length) { list.append(el("div", { class: "group", text: "Recent" })); rest.forEach(s => list.append(row(s))); }
}
function row(s) {
  const more = el("button", { class: "more", "aria-label": "Chat options", "aria-expanded": "false" },
    svg('<circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/>', 16, true));
  const item = el("div", { class: "item" + (s.id === S.session ? " on" : ""), role: "button", tabindex: "0" },
    s.pinned ? svg('<path d="M12 17v5M9 3h6l-1 6 3 3v2H7v-2l3-3z"/>', 14) : null,
    el("span", { class: "t", text: s.title }), more);
  item.onclick = e => { if (!more.contains(e.target) && !item.querySelector("input")) openSession(s.id); };
  item.onkeydown = e => { if (e.key === "Enter" && e.target === item) openSession(s.id); };
  more.onclick = e => { e.stopPropagation(); menuFor(item, s, more); };
  return item;
}
function menuFor(item, s, btn) {
  document.querySelectorAll(".pop").forEach(p => p.remove());
  btn.setAttribute("aria-expanded", "true");
  const pop = el("div", { class: "pop", role: "menu" },
    el("button", { role: "menuitem", onclick: () => { pop.remove(); rename(item, s); } }, svg('<path d="M4 20h4L19 9l-4-4L4 16z"/>', 16), "Rename"),
    el("button", { role: "menuitem", onclick: async () => { pop.remove(); await patchSession(s.id, { pinned: !s.pinned }); toast(s.pinned ? "Unpinned" : "Pinned"); } },
      svg('<path d="M12 17v5M9 3h6l-1 6 3 3v2H7v-2l3-3z"/>', 16), s.pinned ? "Unpin" : "Pin"),
    el("button", { role: "menuitem", class: "danger", onclick: () => { pop.remove(); removeSession(s); } }, svg('<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>', 16), "Delete"));
  item.append(pop);
  setTimeout(() => document.addEventListener("click", function off(e) {
    if (!pop.contains(e.target)) { pop.remove(); btn.setAttribute("aria-expanded", "false"); document.removeEventListener("click", off); }
  }), 0);
}
function rename(item, s) {
  const t = item.querySelector(".t");
  const inp = el("input", { value: s.title, maxlength: "80", "aria-label": "Chat name" });
  t.replaceWith(inp); inp.focus(); inp.select();
  let done = false;
  const finish = async save => {
    if (done) return; done = true;
    const v = inp.value.trim();
    if (save && v && v !== s.title) { await patchSession(s.id, { title: v }); if (s.id === S.session) $("title").textContent = v; toast("Renamed"); }
    else renderList();
  };
  inp.onkeydown = e => { if (e.key === "Enter") finish(true); if (e.key === "Escape") finish(false); };
  inp.onblur = () => finish(true);
}
async function patchSession(id, body) {
  try { await api("/sessions/" + id, { method: "PATCH", body }); await loadSessions(); } catch (ex) { toast(ex.message); }
}
function removeSession(s) {
  panel("Delete chat?", `"${s.title}" and its messages will be deleted. Your bookings and wallet history stay safe.`,
    el("div", { class: "actions" },
      el("button", { class: "btn solid", style: "background:#EB5757;color:#fff", onclick: async () => {
        closePanel();
        try { await api("/sessions/" + s.id, { method: "DELETE" }); if (s.id === S.session) newChat(); await loadSessions(); toast("Chat deleted"); }
        catch (ex) { toast(ex.message); }
      } }, "Delete"),
      el("button", { class: "btn", onclick: closePanel }, "Cancel")));
}
$("search").oninput = renderList;

async function openSession(id) {
  closeDrawers();
  try {
    const data = await api(`/sessions/${id}/messages`);
    S.session = id; $("title").textContent = data.title;
    if (data.memory && data.memory.area) setArea(data.memory.area);
    inner.replaceChildren();
    const msgs = data.messages; const lastBot = msgs.map(m => m.role).lastIndexOf("assistant");
    msgs.forEach((m, i) => m.role === "user" ? addUser(m.content) : addBot(m, i !== lastBot));
    renderList(); scrollDown(); loadTraces();
  } catch (ex) { toast(ex.message); }
}
function newChat() {
  S.session = null; $("title").textContent = "New chat"; renderWelcome(); renderList();
  $("turns").replaceChildren(); closeDrawers(); input.focus();
}
$("newChat").onclick = newChat;

/* ---------------------------------------------------------------- rendering */
function svg(paths, size = 18, fill) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("width", size); s.setAttribute("height", size);
  s.setAttribute("fill", fill ? "currentColor" : "none"); s.setAttribute("stroke", "currentColor");
  s.setAttribute("stroke-width", "1.8"); s.setAttribute("stroke-linecap", "round"); s.setAttribute("stroke-linejoin", "round");
  s.innerHTML = paths; return s;
}
function renderWelcome() {
  inner.replaceChildren(el("div", { class: "welcome" },
    el("div", { class: "faces" }, ...Object.values(AGENTS).slice(0, 5).map(a => el("img", { src: `assets/agents/${a.img}.webp`, alt: "" }))),
    el("h1", { text: S.user && !S.user.is_guest ? `Hi ${S.user.name.split(" ")[0]}, how can I help?` : "How can I help today?" }),
    el("p", { text: "Book home services or a doctor, ask about refunds and policies, or pay a bill. English or Roman Urdu both work." }),
    el("div", { class: "sugs" }, ...[
      "AC repair in DHA tomorrow morning", "Clifton mein GP appointment kal subah",
      "Agar plumber na aaye to refund milega?", "Bijli ka bill 3500 pay karo", "Show my bookings",
    ].map(t => el("button", { class: "sug", onclick: () => send(t) }, t)))));
}
function addUser(text) { inner.append(el("div", { class: "msg user" }, el("div", { class: "bubble", text }))); scrollDown(); }
function agentOf(key) { return AGENTS[key] || AGENTS.orchestrator; }
function addBot(m, historic) {
  const a = agentOf(m.agent);
  const meta = m.usage ? `${(m.usage.total_ms / 1000).toFixed(1)}s` : "";
  const body = el("div", { class: "bot" },
    el("div", { class: "who" }, a.name, meta ? el("span", { class: "meta", text: meta }) : null),
    el("div", { class: "text", text: m.content ?? m.reply }));
  const cards = (m.cards || []).map(c => card(c, historic)).filter(Boolean);
  if (cards.length) body.append(el("div", { class: "cards" }, ...cards));
  const sugs = !historic && m.suggestions && m.suggestions.length && !(m.cards || []).some(c => c.type === "confirmation")
    ? el("div", { class: "sugs", style: "justify-content:flex-start;margin-top:12px" }, ...m.suggestions.map(t => el("button", { class: "sug", onclick: () => send(t) }, t))) : null;
  if (sugs) body.append(sugs);
  const node = el("div", { class: "msg", style: `--c:${a.c}` },
    el("div", { class: "bot-face" }, el("img", { src: `assets/agents/${a.img}.webp`, alt: "" })), body);
  inner.append(node); scrollDown(); return node;
}

function card(c, historic) {
  switch (c.type) {
    case "providers": return el("div", { class: "provs" }, ...c.items.map(p => el("div", { class: "prov" },
      el("div", { class: "row" }, el("span", { class: "nm", text: p.name }),
        p.verified ? el("span", { class: "badge", text: "Verified" }) : el("span", { class: "badge gray", text: "Not verified" }),
        el("span", { class: "star", text: "★ " + p.rating.toFixed(1) }), el("span", { class: "badge gray", text: p.years + " yrs" }),
        el("span", { class: "price", text: `${pkr(p.price_min)} – ${Number(p.price_max).toLocaleString()}` })),
      el("div", { class: "slots" }, ...p.slots.map(s => el("button", { class: "slot", disabled: historic,
        onclick: () => send("", { selection: { provider_id: p.provider_id, date: s.date, slot: s.slot } }, `${p.name}, ${s.label}`) }, s.label))))));
    case "confirmation": {
      const s = c.summary, kv = el("div", { class: "kv" });
      const rows = c.kind === "book" ? [["Service", s.service], ["Provider", s.provider + (s.rating ? ` · ★ ${s.rating}` : "")], ["When", s.when], ["Area", s.area], ["Visit charge", pkr(s.amount)], ["Final quote up to", pkr(s.price_max)]]
        : c.kind === "cancel" ? [["Booking", s.booking_id], ["Service", s.service], ["When", s.when], ["Late fee", pkr(s.fee)], ["Refund", pkr(s.refund)]]
        : [["Bill", s.bill], ["Amount", pkr(s.amount)], ["Wallet now", pkr(s.wallet_balance)]];
      rows.forEach(([k, v]) => kv.append(el("span", { text: k }), el("b", { text: v })));
      const acts = el("div", { class: "actions" });
      if (historic) acts.append(el("span", { class: "done", text: "This confirmation is closed." }));
      else acts.append(
        el("button", { class: "btn solid", onclick: () => decide(c.action_id, "confirm", acts) }, c.kind === "cancel" ? "Yes, cancel it" : c.kind === "pay_bill" ? "Yes, pay" : "Yes, confirm"),
        el("button", { class: "btn", onclick: () => decide(c.action_id, "decline", acts) }, "No"));
      return el("div", { class: "card confirm" }, el("div", { class: "who", text: "Please confirm" }), kv, acts);
    }
    case "booking": { const b = c.booking; return el("div", { class: "card ok-card" },
      el("div", { class: "ok-head" }, svg('<path d="M5 12l5 5L20 7"/>', 18), b.status === "cancelled" ? "Booking cancelled" : "Booking confirmed"),
      el("div", { class: "kv" }, ...[["Booking ID", b.booking_id], ["Service", b.service], ["Provider", b.provider], ["When", b.when], ["Area", b.area],
        [b.status === "cancelled" ? "Refunded" : "Charged", pkr(b.status === "cancelled" ? b.refund ?? b.refund_amount : b.amount)]]
        .flatMap(([k, v]) => [el("span", { text: k }), el("b", { text: v ?? "—" })]))); }
    case "receipt": return el("div", { class: "card ok-card" }, el("div", { class: "ok-head" }, svg('<path d="M5 12l5 5L20 7"/>', 18), "Payment done"),
      el("div", { class: "kv" }, el("span", { text: "Bill" }), el("b", { text: c.bill }), el("span", { text: "Amount" }), el("b", { text: pkr(c.amount) }),
        el("span", { text: "Reference" }), el("b", { text: c.reference }), el("span", { text: "Wallet balance" }), el("b", { text: pkr(c.wallet_balance) })));
    case "policy_sources": return el("div", { class: "card" }, el("div", { class: "who", text: "From the Sahulat policy" }),
      ...c.items.map(i => el("div", { class: "src" }, el("span", { text: i.section }), i.text)));
    case "area_picker": return el("div", { class: "card" }, el("div", { class: "who", text: "Choose your area" }),
      el("div", { class: "areas" }, el("button", { class: "slot", disabled: historic, onclick: () => { localStorage.removeItem("evera_area"); S.area = null; detectLocation().then(() => S.area && send("My area is " + S.area)); } }, "Use my location"),
        ...S.areas.map(a => el("button", { class: "slot", disabled: historic, onclick: () => { setArea(a); send(a); } }, a))));
    case "ticket": return el("div", { class: "card" }, el("div", { class: "tk" + (c.urgent ? " urgent" : "") },
      svg('<path d="M4 7h16v4a2 2 0 0 0 0 4v4H4v-4a2 2 0 0 0 0-4z"/>', 18), el("span", {}, el("b", { text: c.urgent ? "Urgent ticket " : "Support ticket " }), c.ticket_id, " · human team 9am to 9pm")));
    case "wallet": return el("div", { class: "card" }, el("div", { class: "kv" },
      el("span", { text: "Demo wallet" }), el("b", { text: pkr(c.balance) }), el("span", { text: "Spent this chat" }), el("b", { text: `${pkr(c.session_spent)} of ${pkr(c.limit)}` })),
      c.history.length ? txTable(c.history) : null);
    case "bookings": return el("div", { class: "card" }, bookingTable(c.items));
    case "historic_booking": { const b = c.booking; return el("div", { class: "card" }, el("div", { class: "kv" },
      ...[["Booking", b.booking_id], ["Service", b.service], ["Area", b.area], ["Date", b.scheduled_for], ["Status", b.status], ["Refund eligible", b.refund_eligible ? "Yes" : "No"]]
        .flatMap(([k, v]) => [el("span", { text: k }), el("b", { text: v })]))); }
    default: return null;
  }
}
const bookingTable = items => el("table", { class: "mini" }, el("tbody", {}, ...items.map(b => el("tr", {},
  el("td", {}, el("b", { text: b.service }), el("div", { style: "color:var(--muted);font-size:12px", text: `${b.provider} · ${b.when} · ${b.booking_id}` })),
  el("td", { text: b.status === "cancelled" ? "Cancelled" : pkr(b.amount) })))));
const txTable = items => el("table", { class: "mini" }, el("tbody", {}, ...items.map(t => el("tr", {},
  el("td", { text: t.description }), el("td", { text: (t.kind === "refund" ? "+ " : "− ") + pkr(t.amount) })))));

/* ---------------------------------------------------------------- sending */
function typingNode(agentKey) {
  const a = agentOf(agentKey);
  const status = el("span", { class: "status", text: STATUS[0] });
  const node = el("div", { class: "msg", style: `--c:${a.c}` }, el("div", { class: "bot-face" }, el("img", { src: `assets/agents/${a.img}.webp`, alt: "" })),
    el("div", { class: "bot" }, el("div", { class: "who", text: "Evera" }), el("div", {}, el("span", { class: "typing" }, el("i"), el("i"), el("i")), status)));
  let i = 0; const t = setInterval(() => { i = Math.min(i + 1, STATUS.length - 1); status.textContent = STATUS[i]; }, 1300);
  node.stop = () => { clearInterval(t); node.remove(); };
  inner.append(node); scrollDown(); return node;
}
async function send(text, extra = {}, shown) {
  text = (text || "").trim();
  if (S.busy || (!text && !extra.selection && !extra.action)) return;
  if (!S.token) return openAuth();
  if (!S.session && !inner.querySelector(".msg")) inner.replaceChildren();
  if (text || shown) addUser(text || shown);
  input.value = ""; autosize(); S.busy = true; sendBtn.disabled = true;
  const typing = typingNode("orchestrator");
  try {
    const data = await api("/chat", { method: "POST", body: { message: text, session_id: S.session, area: S.area || null, ...extra } });
    typing.stop();
    const isNew = !S.session; S.session = data.session_id;
    if (data.memory && data.memory.area && data.memory.area !== S.area) setArea(data.memory.area);
    addBot(data, false);
    addTurn(data.trace, data.usage, data.agent);
    document.documentElement.style.setProperty("--accent", agentOf(data.agent).c === "#F2C94C" ? "#C9A35C" : agentOf(data.agent).c);
    if (data.cards.some(c => ["booking", "receipt", "wallet"].includes(c.type))) refreshWallet();
    if (isNew) { await loadSessions(); const s = S.sessions.find(x => x.id === S.session); if (s) $("title").textContent = s.title; }
  } catch (ex) {
    typing.stop();
    addBot({ agent: "orchestrator", content: ex.message, cards: [] }, true);
  } finally { S.busy = false; sendBtn.disabled = !input.value.trim(); input.focus(); }
}
function decide(actionId, decision, acts) {
  acts.replaceChildren(el("span", { class: "done", text: decision === "confirm" ? "Confirming…" : "Cancelled by you." }));
  send("", { action: { action_id: actionId, decision } }, decision === "confirm" ? "Yes, confirm" : "No");
}
async function refreshWallet() { try { setWallet((await api("/wallet")).balance); } catch { /* ignore */ } }

function autosize() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 160) + "px"; }
input.addEventListener("input", () => { autosize(); sendBtn.disabled = !input.value.trim() || S.busy; });
input.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(input.value); } });
$("form").onsubmit = e => { e.preventDefault(); send(input.value); };

/* ---------------------------------------------------------------- trace panel */
async function loadChain() {
  try {
    const h = await fetch("/api/health").then(r => r.json());
    const chain = $("chain"); chain.replaceChildren();
    (h.llm_chain.length ? h.llm_chain : ["rule-based parser"]).forEach((m, i) => chain.append(el("span", { text: `${i + 1}. ${m}` })));
    chain.append(el("span", { text: "fallback: rules" }));
  } catch { /* ignore */ }
}
function addTurn(steps, usage, agent) {
  if (!steps || !steps.length) return;
  const models = usage && usage.models_used && usage.models_used.length ? usage.models_used.join(", ") : "rules";
  const turn = el("div", { class: "turn" },
    el("div", { class: "turn-h" }, el("b", { text: agentOf(agent).name }),
      el("span", { text: usage ? `${Math.round(usage.total_ms)} ms · ${usage.tokens_in + usage.tokens_out} tokens · ${models}` : "" })),
    ...steps.map(s => {
      const st = el("div", { class: "step" },
        el("span", { class: "ty " + s.type, text: s.type }),
        el("span", { class: "nm" }, s.name, s.status !== "ok" ? el("span", { class: "st-" + s.status, text: " · " + s.status }) : null),
        el("span", { class: "ms", text: s.latency_ms != null ? `${Math.round(s.latency_ms)} ms` : "" }),
        s.detail ? el("pre", { text: s.detail }) : null);
      st.onclick = () => st.classList.toggle("open");
      return st;
    }));
  $("turns").prepend(turn);
}
async function loadTraces() {
  $("turns").replaceChildren();
  if (!S.session) return;
  try {
    const { traces } = await api(`/sessions/${S.session}/traces`);
    const byTurn = new Map();
    traces.forEach(t => { if (!byTurn.has(t.turn_id)) byTurn.set(t.turn_id, []); byTurn.get(t.turn_id).push(t); });
    for (const steps of byTurn.values()) {
      const reply = steps.find(s => s.type === "agent" && s.name.endsWith(".reply"));
      const ms = steps.reduce((a, s) => a + (s.latency_ms || 0), 0);
      const tok = steps.reduce((a, s) => a + (s.tokens_in || 0) + (s.tokens_out || 0), 0);
      const models = [...new Set(steps.filter(s => s.type === "llm" && s.status === "ok").map(s => s.model))];
      addTurn(steps, { total_ms: ms, tokens_in: tok, tokens_out: 0, models_used: models }, reply ? reply.name.split(".")[0] : "orchestrator");
    }
  } catch { /* ignore */ }
}
$("traceBtn").onclick = () => { const o = app.classList.toggle("trace-open"); $("traceBtn").classList.toggle("on", o); $("traceBtn").setAttribute("aria-pressed", o); app.classList.remove("side-open"); };

/* ---------------------------------------------------------------- drawers & panels */
function closeDrawers() { app.classList.remove("side-open"); if (innerWidth <= 1100) { app.classList.remove("trace-open"); $("traceBtn").classList.remove("on"); } }
$("openSide").onclick = () => app.classList.add("side-open");
$("scrim").onclick = closeDrawers;
document.querySelectorAll("[data-close]").forEach(b => b.onclick = () => {
  app.classList.remove(b.dataset.close === "side" ? "side-open" : "trace-open");
  if (b.dataset.close === "trace") $("traceBtn").classList.remove("on");
});
function panel(title, lead, ...content) {
  const body = $("panelBody");
  body.replaceChildren(el("div", { class: "row2" }, el("h2", { text: title }),
    el("button", { class: "ibtn", "aria-label": "Close", onclick: closePanel }, svg('<path d="M6 6l12 12M18 6L6 18"/>', 18))),
    lead ? el("p", { class: "lead", text: lead }) : null, ...content);
  $("panelModal").classList.add("open");
}
function closePanel() { $("panelModal").classList.remove("open"); }
$("panelModal").onclick = e => { if (e.target.id === "panelModal") closePanel(); };
document.addEventListener("keydown", e => { if (e.key === "Escape") { closePanel(); closeDrawers(); } });

$("openBookings").onclick = async () => {
  closeDrawers();
  try { const { bookings } = await api("/bookings");
    panel("My bookings", bookings.length ? "Saved in your account. They stay after you close the app." : "No bookings yet. Ask Evera to book something.", bookings.length ? bookingTable(bookings) : null);
  } catch (ex) { toast(ex.message); }
};
async function walletPanel() {
  closeDrawers();
  try { const w = await api("/wallet");
    panel("Demo wallet", "Simulated money for this demo. No card or bank is ever charged.",
      el("div", { class: "kv" }, el("span", { text: "Balance" }), el("b", { text: pkr(w.balance) }), el("span", { text: "Limit per chat" }), el("b", { text: pkr(w.session_limit) })),
      w.history.length ? txTable(w.history) : el("p", { class: "lead", text: "No transactions yet." }));
  } catch (ex) { toast(ex.message); }
}
$("openWallet").onclick = walletPanel; $("walletPill").onclick = walletPanel;

$("openSettings").onclick = () => {
  closeDrawers();
  const u = S.user || {};
  const name = el("input", { class: "field", id: "sName", value: u.is_guest ? "" : u.name || "", placeholder: "Your name", disabled: u.is_guest });
  const area = el("select", { class: "field", id: "sArea" }, el("option", { value: "" }, "Detect automatically"),
    ...S.areas.map(a => el("option", { value: a, selected: a === S.area }, a)));
  const lang = el("select", { class: "field", id: "sLang" }, ...[["", "Match my messages"], ["en", "English"], ["roman_ur", "Roman Urdu"]]
    .map(([v, t]) => el("option", { value: v, selected: (u.language || "") === v }, t)));
  const err = el("div", { class: "err" });
  panel("Settings", u.is_guest ? "You're using a guest account. Create an account to keep your data on any device." : "Manage your profile and preferences.",
    el("label", { for: "sName", text: "Name" }), name,
    el("label", { for: "sArea", text: "Default area" }), area,
    el("label", { for: "sLang", text: "Reply language" }), lang, err,
    el("div", { class: "actions", style: "margin-top:16px" },
      el("button", { class: "btn solid", onclick: async () => {
        const body = {}; if (!u.is_guest && name.value.trim()) body.name = name.value.trim();
        if (area.value) body.area = area.value; if (lang.value) body.language = lang.value;
        try { await api("/auth/me", { method: "PATCH", body }); if (area.value) setArea(area.value); else { localStorage.removeItem("evera_area"); S.area = null; detectLocation(); }
          await loadMe(); closePanel(); toast("Settings saved"); } catch (ex) { err.textContent = ex.message; }
      } }, "Save"),
      u.is_guest ? el("button", { class: "btn", onclick: () => { closePanel(); logout(); openAuth("signup"); } }, "Create account")
        : el("button", { class: "btn", onclick: () => logout() }, "Sign out")));
};

/* ---------------------------------------------------------------- boot */
async function boot() {
  renderWelcome();
  fetch("/api/meta").then(r => r.json()).then(m => { S.areas = m.areas; setupGoogle(m.google_client_id); }).catch(() => {});
  if (!S.token) { openAuth(new URLSearchParams(location.search).get("auth") === "signup" ? "signup" : "login"); return; }
  try {
    await loadMe();
    renderWelcome(); await loadSessions(); loadChain(); detectLocation();
    const q = new URLSearchParams(location.search).get("q"); if (q) send(q);
  } catch { /* api() already handled 401 */ }
}
if (S.token && new URLSearchParams(location.search).get("auth")) history.replaceState(null, "", "chat.html");
boot();
})();
