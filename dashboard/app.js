"use strict";
/* AquaSense AI dashboard. Plain JavaScript, no libraries, no build step.
   All server data is written with textContent / SVG attributes only (never innerHTML). */

const $ = (id) => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";
const TZ = "Asia/Dhaka";
const ONLINE_SECONDS = 120;

const REASONS = {
  hard_low: "মাটি খুব শুকনো (৩০%-এর নিচে): ডিভাইস সবসময় পানি দেয়।",
  hard_high: "মাটি যথেষ্ট ভেজা (৬০% বা তার বেশি): ডিভাইস কখনো পানি দেয় না।",
  rain_expected: "শিগগিরই বৃষ্টির সম্ভাবনা আছে, তাই সেচ দেওয়া হচ্ছে না।",
  forecast_dry: "পূর্বাভাস বলছে ২ ঘণ্টার মধ্যে মাটির আর্দ্রতা ৩০%-এর নিচে নামবে।",
  model1: "সেচ মডেল সিদ্ধান্ত নিয়েছে (মাটি, তাপমাত্রা ও আর্দ্রতা দেখে)।",
  no_weather_safe: "আবহাওয়ার তথ্য নেই, তাই নিরাপদ সিদ্ধান্ত: পাম্প বন্ধ।",
  manual_on: "এই ওয়েবসাইট থেকে হাতে দেওয়া নির্দেশ: পাম্প চালু।",
  manual_off: "এই ওয়েবসাইট থেকে হাতে দেওয়া নির্দেশ: পাম্প বন্ধ।",
};

const state = { token: null, api: null, n: 100, rows: [], device: null, timer: null, logTimer: null, busy: false, armed: false };

// ------------------------------------------------------------------ small helpers
function store(kind, key, value) {
  try {
    const s = kind === "session" ? sessionStorage : localStorage;
    if (value === undefined) return s.getItem(key);
    if (value === null) s.removeItem(key); else s.setItem(key, value);
  } catch (e) { /* storage can be blocked: the page still works */ }
  return null;
}
const fmtTime = (iso) => new Intl.DateTimeFormat("bn-BD", { timeZone: TZ, day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }).format(new Date(iso));
const fmtClock = (iso) => new Intl.DateTimeFormat("bn-BD", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(iso));
const num = (v, d = 1) => (v === null || v === undefined ? "–" : Number(v).toFixed(d));
function el(tag, text, cls) { const e = document.createElement(tag); if (text !== undefined) e.textContent = text; if (cls) e.className = cls; return e; }
function ago(seconds) {
  if (seconds < 90) return `${Math.round(seconds)} সেকেন্ড আগে`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} মিনিট আগে`;
  if (seconds < 172800) return `${(seconds / 3600).toFixed(1)} ঘণ্টা আগে`;
  return `${Math.round(seconds / 86400)} দিন আগে`;
}
function setMsg(node, text, kind) { node.textContent = text || ""; node.className = "msg" + (kind ? " " + kind : ""); }

// ------------------------------------------------------------------------- API
class AuthError extends Error {}
async function api(path, opts = {}) {
  const headers = Object.assign({ Authorization: `Bearer ${state.token}` }, opts.headers || {});
  const res = await fetch(state.api + path, Object.assign({}, opts, { headers }));
  if (res.status === 401 || res.status === 503) {
    let detail = ""; try { detail = (await res.json()).detail; } catch (e) {}
    throw new AuthError(res.status === 503 ? "সার্ভারে ADMIN_TOKEN সেট করা নেই।" : "অ্যাডমিন টোকেন ভুল।");
  }
  return res;
}
async function getJSON(path) {
  const res = await api(path);
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`সার্ভার সমস্যা জানিয়েছে (কোড ${res.status})`);
  return res.json();
}

// ------------------------------------------------------------------------ login
function apiBase() {
  const saved = store("local", "aquasense_api");
  return (saved || window.AQUASENSE_API || "").replace(/\/+$/, "");
}
function showLogin(message) {
  stopPolling();
  state.token = null;
  store("session", "aquasense_token", null);
  $("dash").hidden = true; $("login").hidden = false;
  $("logoutBtn").hidden = true; $("devicePill").hidden = true;
  $("apiInput").value = apiBase();
  setMsg($("loginMsg"), message || "", message ? "err" : "");
  $("tokenInput").focus();
}
async function tryLogin(token, base, fromForm) {
  state.token = token; state.api = base;
  try {
    const res = await fetch(base + "/api/me", { headers: { Authorization: `Bearer ${token}` } });
    if (res.status === 401) throw new AuthError("অ্যাডমিন টোকেন ভুল।");
    if (res.status === 503) throw new AuthError("সার্ভারে ADMIN_TOKEN সেট করা নেই।");
    if (!res.ok) throw new Error(`সার্ভার সমস্যা জানিয়েছে (কোড ${res.status})`);
    const me = await res.json();
    store("session", "aquasense_token", token);
    if (base !== (window.AQUASENSE_API || "").replace(/\/+$/, "")) store("local", "aquasense_api", base);
    else store("local", "aquasense_api", null);
    startDashboard(me);
  } catch (err) {
    const msg = err instanceof AuthError ? err.message
      : "সার্ভারে পৌঁছানো যায়নি। ফ্রি প্ল্যানে সার্ভার ঘুমিয়ে থাকলে জাগতে এক মিনিট পর্যন্ত লাগে, একটু পরে আবার চেষ্টা করুন।";
    if (fromForm) { $("login").hidden = false; setMsg($("loginMsg"), msg, "err"); } else showLogin(msg);
  }
}

// -------------------------------------------------------------------- dashboard
function startDashboard(me) {
  $("login").hidden = true; $("dash").hidden = false; $("logoutBtn").hidden = false;
  fillMinutes(me.max_manual_minutes || 30);
  refresh(true);
  state.timer = setInterval(() => { if (!document.hidden) refresh(false); }, 10000);
  state.logTimer = setInterval(() => { if (!document.hidden) loadHistory(); }, 30000);
}
function stopPolling() { clearInterval(state.timer); clearInterval(state.logTimer); }
function fillMinutes(max) {
  const sel = $("minutesSel"); sel.textContent = "";
  [1, 2, 5, 10, 15, 30, 60].filter((m) => m <= max).forEach((m) => {
    const o = el("option", m === 1 ? "১ মিনিট" : `${m} মিনিট`); o.value = m; sel.appendChild(o);
  });
  sel.value = String(Math.min(5, max));
}
function banner(text) { const b = $("banner"); b.hidden = !text; b.textContent = text || ""; }

async function refresh(first) {
  try {
    const latest = await getJSON("/api/latest");
    banner("");
    if (latest === null) { renderEmpty(); } else { state.device = latest.device; renderLatest(latest); await loadManual(); }
    if (first) await loadHistory();
  } catch (err) {
    if (err instanceof AuthError) return showLogin(err.message);
    banner("সার্ভারের সাথে এখন যোগাযোগ হচ্ছে না। ফ্রি প্ল্যানে সার্ভার জাগতে এক মিনিট পর্যন্ত লাগতে পারে। প্রতি ১০ সেকেন্ডে আবার চেষ্টা চলছে…");
    setPill(null);
  }
}

function setPill(ageSeconds) {
  const p = $("devicePill"); p.hidden = false; p.textContent = "";
  p.className = "pill";
  if (ageSeconds === null) { p.appendChild(el("span", "", "dot")); p.appendChild(document.createTextNode("সার্ভার অফলাইন")); p.classList.add("bad"); return; }
  const online = ageSeconds <= ONLINE_SECONDS;
  p.classList.add(online ? "good" : "bad");
  p.appendChild(el("span", "", "dot"));
  p.appendChild(document.createTextNode(online ? "ডিভাইস অনলাইন" : `ডিভাইস ${ago(ageSeconds).replace(" আগে", "")} ধরে চুপ`));
}

function renderEmpty() {
  $("moistureVal").textContent = "–"; $("pumpVal").textContent = "–";
  $("pumpReason").textContent = "এখনো কোনো রিডিং আসেনি। ডিভাইস প্রথম রিপোর্ট পাঠানোর সাথে সাথেই এখানে দেখা যাবে।";
  setPill(null); $("devicePill").lastChild.textContent = "এখনো তথ্য নেই";
}

function renderLatest(r) {
  $("moistureVal").textContent = num(r.moisture, 0);
  $("meterFill").style.width = Math.max(0, Math.min(100, r.moisture)) + "%";
  $("meter").setAttribute("aria-label", `মাটির আর্দ্রতা ${num(r.moisture, 0)} শতাংশ`);

  const stale = r.age_seconds > ONLINE_SECONDS;
$("pumpVal").textContent = (r.pump_reported ? "চালু" : "বন্ধ") + (stale ? " (শেষ জানা)" : "");
$("pumpVal").className = stale ? "stale" : (r.pump_reported ? "on" : "off");
$("meterFill").style.background = r.moisture < 30 ? "var(--mati)" : r.moisture <= 60 ? "var(--dhan)" : "var(--series-1)";
  $("pumpReason").textContent = `সার্ভারের সিদ্ধান্ত: পাম্প ${r.pump_decision ? "চালু" : "বন্ধ"}। ${REASONS[r.reason] || r.reason}${stale ? " (ডিভাইস অনেকক্ষণ রিপোর্ট করেনি, তাই পাম্পের অবস্থা শেষ জানা তথ্য।)" : ""}`;

  $("tempVal").textContent = num(r.temp, 1);
  const w = [];
  if (r.humidity !== null) w.push(`আর্দ্রতা ${num(r.humidity, 0)}%`);
  if (r.rain_prob !== null) w.push(`আগামী ৩ ঘণ্টায় বৃষ্টির সম্ভাবনা ${num(r.rain_prob, 0)}%`);
  $("weatherLine").textContent = w.length ? w.join(" · ") : "আবহাওয়ার তথ্য নেই (সার্ভারে LAT ও LON সেট করুন)।";

  $("ageVal").textContent = ago(r.age_seconds);
  $("whenLine").textContent = `${fmtTime(r.ts_utc)} (ঢাকা)`;
  setPill(r.age_seconds);
  $("faultBanner").hidden = !r.fault_flag;
  renderForecast(r);
}

function renderForecast(r) {
  const tb = $("forecastTable").tBodies[0]; tb.textContent = "";
  const rows = [["2 ঘণ্টা পরে", r.forecast_2h], ["4 ঘণ্টা পরে", r.forecast_4h], ["6 ঘণ্টা পরে", r.forecast_6h], ["12 ঘণ্টা পরে", r.forecast_12h]];
  const have = rows.some((x) => x[1] !== null);
  rows.forEach(([label, v]) => { const tr = el("tr"); tr.appendChild(el("th", label)); tr.appendChild(el("td", v === null ? "–" : `${num(v, 0)} %`)); tb.appendChild(tr); });
  if (!have) {
    $("forecastNote").textContent = "পূর্বাভাসের জন্য যথেষ্ট ইতিহাস এখনো নেই। ফাঁক ছাড়া শেষ ২৫ ঘণ্টার রিডিং লাগে।";
  } else if (r.eta_below_30_h === 0) {
    $("forecastNote").textContent = "মাটি এখনই ৩০% বা তার নিচে আছে।";
  } else if (r.eta_below_30_h === null) {
    $("forecastNote").textContent = "পরের ১২ ঘণ্টায় ৩০%-এর নিচে নামার আভাস নেই।";
  } else {
    $("forecastNote").textContent = `প্রায় ${num(r.eta_below_30_h, 1)} ঘণ্টায় ৩০%-এর নিচে নামবে বলে আশা করা হচ্ছে।`;
  }
}

// ------------------------------------------------------------------ manual pump
let countdown = null;
async function loadManual() {
  if (!state.device) return;
  const m = await getJSON("/api/manual?device=" + encodeURIComponent(state.device));
  renderManual(m);
}
function renderManual(m) {
  clearInterval(countdown);
  const node = $("manualState");
  if (!m || m.mode === "auto") { node.textContent = "স্বয়ংক্রিয় (AI সিদ্ধান্ত নেয়)"; return; }
  let left = m.seconds_left;
  const draw = () => { node.textContent = `হাতে নিয়ন্ত্রণ: পাম্প ${m.mode === "on" ? "চালু" : "বন্ধ"}, বাকি ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`; };
  draw();
  countdown = setInterval(() => { left = Math.max(0, left - 1); draw(); if (left === 0) { clearInterval(countdown); loadManual().catch(() => {}); } }, 1000);
}
async function sendManual(action) {
  if (!state.device) return setMsg($("manualMsg"), "এখনো কোনো ডিভাইস রিপোর্ট করেনি।", "err");
  const body = { device: state.device, action };
  if (action !== "auto") body.minutes = Number($("minutesSel").value);
  state.busy = true;
  try {
    const res = await api("/api/manual", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!res.ok) throw new Error(res.status === 422 ? "সার্ভার এই সময়কাল গ্রহণ করেনি।" : `সার্ভার সমস্যা জানিয়েছে (কোড ${res.status})`);
    renderManual(await res.json());
    setMsg($("manualMsg"), action === "auto" ? "স্বয়ংক্রিয় মোডে ফেরানো হয়েছে।" : `নির্দেশ পাঠানো হয়েছে: ${body.minutes} মিনিটের জন্য পাম্প ${action === "on" ? "চালু" : "বন্ধ"}।`, "ok");
  } catch (err) {
    if (err instanceof AuthError) return showLogin(err.message);
    setMsg($("manualMsg"), err.message === "Failed to fetch" ? "সার্ভারে পৌঁছানো যায়নি।" : err.message, "err");
  } finally { state.busy = false; disarm(); }
}
// Pump ON needs a second click ("Confirm"), so it cannot start by accident.
let armTimer = null;
function disarm() { state.armed = false; clearTimeout(armTimer); $("onBtn").textContent = "পাম্প চালু করুন"; }
function onClick() {
  if (!state.armed) {
    state.armed = true; $("onBtn").textContent = `নিশ্চিত করুন: ${$("minutesSel").value} মিনিট চালু`;
    armTimer = setTimeout(disarm, 5000); return;
  }
  clearTimeout(armTimer); sendManual("on");
}

// ---------------------------------------------------------------------- history
async function loadHistory() {
  try {
    const data = await getJSON(`/api/logs?limit=${state.n}`);
    state.rows = (data ? data.rows : []).slice().reverse();     // oldest first
    drawChart(); renderTables();
  } catch (err) { if (err instanceof AuthError) showLogin(err.message); }
}
function renderTables() {
  const rows = state.rows.slice().reverse();                    // newest first
  const t = $("logTable"); t.textContent = "";
  const head = el("tr");
  ["সময় (ঢাকা)", "আর্দ্রতা", "পাম্প", "সার্ভার", "কারণ", "বৃষ্টি %", "২ ঘণ্টা পরে"].forEach((h) => head.appendChild(el("th", h)));
  const thead = el("thead"); thead.appendChild(head); t.appendChild(thead);
  const body = el("tbody");
  rows.slice(0, 15).forEach((r) => {
    const tr = el("tr");
    [fmtTime(r.ts_utc), `${num(r.moisture, 0)} %`, r.pump_reported ? "চালু" : "বন্ধ", r.pump_decision ? "চালু" : "বন্ধ", REASONS[r.reason] || r.reason,
      r.rain_prob === null ? "–" : num(r.rain_prob, 0), r.forecast_2h === null ? "–" : `${num(r.forecast_2h, 0)} %`].forEach((c) => tr.appendChild(el("td", c)));
    body.appendChild(tr);
  });
  t.appendChild(body);

  const h = $("histTable"); h.textContent = "";
  const ht = el("table"); const hh = el("tr");
  ["সময় (ঢাকা)", "আর্দ্রতা %", "পাম্প"].forEach((x) => hh.appendChild(el("th", x))); ht.appendChild(hh);
  rows.slice(0, 200).forEach((r) => { const tr = el("tr"); [fmtTime(r.ts_utc), num(r.moisture, 1), r.pump_reported ? "চালু" : "বন্ধ"].forEach((c) => tr.appendChild(el("td", c))); ht.appendChild(tr); });
  h.appendChild(ht);
}

// ------------------------------------------------------------------------ chart
function svg(tag, attrs, parent) {
  const n = document.createElementNS(SVG, tag);
  Object.keys(attrs || {}).forEach((k) => n.setAttribute(k, attrs[k]));
  if (parent) parent.appendChild(n);
  return n;
}
function drawChart() {
  const host = $("chart"); host.textContent = "";
  const rows = state.rows;
  if (rows.length < 2) { host.appendChild(el("div", "গ্রাফ আঁকার মতো যথেষ্ট রিডিং এখনো আসেনি।", "empty")); $("chartNote").textContent = ""; return; }
  const W = host.clientWidth || 600, H = host.clientHeight || 280;
  const m = { l: 36, r: 12, t: 10, b: 24 };
  const pw = W - m.l - m.r, ph = H - m.t - m.b;
  const t0 = new Date(rows[0].ts_utc).getTime(), t1 = new Date(rows[rows.length - 1].ts_utc).getTime();
  const span = Math.max(1, t1 - t0);
  const X = (t) => m.l + ((t - t0) / span) * pw;
  const Y = (v) => m.t + (1 - v / 100) * ph;
  const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "সময়ের সাথে মাটির আর্দ্রতা" }, host);

  [0, 25, 50, 75, 100].forEach((v) => {
    svg("line", { x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v), stroke: "var(--grid)", "stroke-width": 1 }, root);
    svg("text", { x: m.l - 6, y: Y(v) + 4, "text-anchor": "end" }, root).textContent = v;
  });
  [30, 60].forEach((v) => {
    svg("line", { x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v), stroke: "var(--text-muted)", "stroke-width": 1, "stroke-dasharray": "4 4", opacity: 0.7 }, root);
  });

  // pump-running wash: one band per run of pump_reported = 1 (a gap in the data ends a run)
  let runStart = null, prevT = null;
  const wash = (a, b) => svg("rect", { x: X(a), y: m.t, width: Math.max(2, X(b) - X(a)), height: ph, fill: "var(--series-2)", opacity: 0.16 }, root);
  rows.forEach((r) => {
    const t = new Date(r.ts_utc).getTime();
    if (r.pump_reported) { if (runStart === null) runStart = t; prevT = t; }
    else if (runStart !== null) { wash(runStart, Math.max(prevT, runStart + 30000)); runStart = null; }
  });
  if (runStart !== null) wash(runStart, Math.max(prevT, runStart + 30000));

  // x labels: about five clock times
  for (let i = 0; i <= 4; i++) {
    const t = t0 + (span * i) / 4;
    svg("text", { x: X(t), y: H - 6, "text-anchor": i === 0 ? "start" : i === 4 ? "end" : "middle" }, root).textContent = fmtClock(new Date(t).toISOString());
  }

  // the line: a gap longer than 10 minutes breaks it instead of drawing a false slope
  let d = "", last = null;
  rows.forEach((r) => {
    const t = new Date(r.ts_utc).getTime();
    d += (last === null || t - last > 600000 ? "M" : "L") + X(t).toFixed(1) + " " + Y(r.moisture).toFixed(1) + " ";
    last = t;
  });
  svg("path", { d, fill: "none", stroke: "var(--series-1)", "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }, root);
  const end = rows[rows.length - 1];
  svg("circle", { cx: X(t1), cy: Y(end.moisture), r: 4, fill: "var(--series-1)", stroke: "var(--surface-1)", "stroke-width": 2 }, root);

  // hover: crosshair + tooltip on the nearest reading
  const cross = svg("line", { y1: m.t, y2: m.t + ph, stroke: "var(--text-muted)", "stroke-width": 1, visibility: "hidden" }, root);
  const dot = svg("circle", { r: 5, fill: "var(--series-1)", stroke: "var(--surface-1)", "stroke-width": 2, visibility: "hidden" }, root);
  const tip = $("tip");
  const times = rows.map((r) => new Date(r.ts_utc).getTime());
  const show = (clientX, clientY) => {
    const box = root.getBoundingClientRect();
    const px = ((clientX - box.left) / box.width) * W;
    const t = t0 + Math.max(0, Math.min(1, (px - m.l) / pw)) * span;
    let lo = 0, hi = times.length - 1;
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (times[mid] < t) lo = mid; else hi = mid; }
    const i = Math.abs(times[lo] - t) <= Math.abs(times[hi] - t) ? lo : hi;
    const r = rows[i];
    cross.setAttribute("x1", X(times[i])); cross.setAttribute("x2", X(times[i])); cross.setAttribute("visibility", "visible");
    dot.setAttribute("cx", X(times[i])); dot.setAttribute("cy", Y(r.moisture)); dot.setAttribute("visibility", "visible");
    tip.textContent = "";
    tip.appendChild(el("div", fmtTime(r.ts_utc)));
    const line = el("div"); line.appendChild(document.createTextNode("আর্দ্রতা ")); line.appendChild(el("b", `${num(r.moisture, 1)} %`)); tip.appendChild(line);
    tip.appendChild(el("div", `পাম্প ${r.pump_reported ? "চালু" : "বন্ধ"} · সার্ভার ${r.pump_decision ? "চালু" : "বন্ধ"}`));
    tip.appendChild(el("div", REASONS[r.reason] || r.reason));
    tip.hidden = false;
    const w = tip.offsetWidth;
    tip.style.left = Math.min(window.innerWidth - w - 8, Math.max(8, clientX + 14)) + "px";
    tip.style.top = Math.max(8, clientY - 70) + "px";
  };
  const hide = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); };
  root.addEventListener("pointermove", (e) => show(e.clientX, e.clientY));
  root.addEventListener("pointerleave", hide);
  root.addEventListener("pointerdown", (e) => show(e.clientX, e.clientY));

  const minutes = Math.round(span / 60000);
  $("chartNote").textContent = `${rows.length}টি রিডিং, ${minutes >= 120 ? (minutes / 60).toFixed(1) + " ঘণ্টার" : minutes + " মিনিটের"} মধ্যে। শেষ রিডিং ${fmtTime(end.ts_utc)} (ঢাকার সময়)।`;
}

// -------------------------------------------------------------------------- CSV
async function downloadCsv() {
  const btn = $("csvBtn"); btn.disabled = true;
  try {
    const res = await api("/api/export.csv");
    if (!res.ok) throw new Error(`সার্ভার সমস্যা জানিয়েছে (কোড ${res.status})`);
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a"); a.href = url; a.download = "aquasense_readings.csv";
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 2000);
  } catch (err) {
    if (err instanceof AuthError) showLogin(err.message); else banner("ডাউনলোড ব্যর্থ হয়েছে। আবার চেষ্টা করুন।");
  } finally { btn.disabled = false; }
}

// ------------------------------------------------------------------------- wiring
function applyTheme(t) { if (t) document.documentElement.setAttribute("data-theme", t); else document.documentElement.removeAttribute("data-theme"); }
function init() {
  applyTheme(store("local", "aquasense_theme2"));
  $("themeBtn").addEventListener("click", () => {
    const dark = document.documentElement.getAttribute("data-theme") === "dark";
    const next = dark ? "light" : "dark"; applyTheme(next); store("local", "aquasense_theme2", next); drawChart();
  });
  $("logoutBtn").addEventListener("click", () => showLogin(""));
  $("loginForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const base = ($("apiInput").value.trim() || apiBase()).replace(/\/+$/, "");
    if (!/^https?:\/\//.test(base)) return setMsg($("loginMsg"), "সার্ভারের ঠিকানা দিন, যেমন https://your-service.onrender.com", "err");
    setMsg($("loginMsg"), "Signing in…");
    tryLogin($("tokenInput").value.trim(), base, true);
    $("tokenInput").value = "";
  });
  $("rangeSeg").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    state.n = Number(b.dataset.n);
    document.querySelectorAll("#rangeSeg button").forEach((x) => x.classList.toggle("on", x === b));
    loadHistory();
  });
  $("onBtn").addEventListener("click", onClick);
  $("offBtn").addEventListener("click", () => { disarm(); sendManual("off"); });
  $("autoBtn").addEventListener("click", () => { disarm(); sendManual("auto"); });
  $("minutesSel").addEventListener("change", disarm);
  $("csvBtn").addEventListener("click", downloadCsv);
  let rz; window.addEventListener("resize", () => { clearTimeout(rz); rz = setTimeout(drawChart, 150); });

  const saved = store("session", "aquasense_token");
  if (saved) tryLogin(saved, apiBase(), false); else showLogin("");
}
// ------------------------------------------------------- বাংলা অঙ্ক
// পেজের সব ইংরেজি সংখ্যা বাংলা সংখ্যায় বদলে দেয় (মূল সাইটের মতো)। ইনপুটের মান ও লিংকের লেখা বদলায় না।
(function () {
  const D = "০১২৩৪৫৬৭৮৯";
  const skipTag = /^(SCRIPT|STYLE|TEXTAREA|A|CODE)$/;
  function fix(n) {
    const p = n.parentNode;
    if (!p || skipTag.test(p.nodeName) || !/[0-9]/.test(n.nodeValue)) return;
    n.nodeValue = n.nodeValue.replace(/[0-9]/g, (d) => D[d]);
  }
  function walk(root) {
    if (root.nodeType === 3) return fix(root);
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let n; while ((n = w.nextNode())) fix(n);
  }
  new MutationObserver((muts) => {
    muts.forEach((m) => {
      if (m.type === "characterData") fix(m.target);
      else m.addedNodes.forEach(walk);
    });
  }).observe(document.body, { subtree: true, childList: true, characterData: true });
  walk(document.body);
})();

init();
