/* লাইভ ড্যাশবোর্ড ও পাম্প নিয়ন্ত্রণ।
   - সার্ভার (GET /api/status) পেলে লাইভ; না পেলে আপনা-আপনি ডেমো মোড (সিমুলেটেড ডেটা, স্পষ্ট ব্যানারসহ)।
   - নিয়ন্ত্রণের টোকেন কোথাও হার্ডকোড নেই; ব্যবহারকারী বসায়, শুধু এই পেজের মেমরিতে থাকে (storage-এ লেখা হয় না)। */
(function () {
  var cfg = window.AQUA_CONFIG || {};
  var LOW = cfg.LOW || 30, HIGH = cfg.HIGH || 60;
  var BASE = (cfg.API_BASE || '').replace(/\/+$/, '');
  var FILE_NO_SERVER = location.protocol === 'file:' && !BASE;
  var POLL = Math.max(2, cfg.POLL_SECONDS || 5) * 1000;
  var $ = function (id) { return document.getElementById(id); };
  var el = {
    banner: $('modeBanner'), bannerTxt: $('modeBannerTxt'), gauge: $('gauge'), gval: $('gaugeVal'), pump: $('pumpPill'), pumpTxt: $('pumpTxt'),
    last: $('lastUpd'), dev: $('devName'), hist: $('histChart'), chartNote: $('chartNote'), dry: $('dryLine'), fcBody: document.querySelector('#fcTable tbody'),
    fcNote: $('fcNote'), form: $('ctlForm'), token: $('tokenIn'), secSel: $('secSel'), holdSel: $('holdSel'), durOn: $('durOn'), durOff: $('durOff'),
    btn: $('ctlBtn'), confirm: $('ctlConfirm'), cfTxt: $('cfTxt'), cfYes: $('cfYes'), cfNo: $('cfNo'), msg: $('ctlMsg'), active: $('ctlActive')
  };
  if (!el.gauge) return;

  var state = { mode: 'connecting', fails: 0, snap: null, snapAt: 0, pending: null, token: '' };
  var pollTimer = null;

  /* ---------- গজ আঁকা ---------- */
  var CX = 150, CY = 150, R = 110;
  function pt(v, r) { var a = Math.PI * (1 - v / 100); return [CX + r * Math.cos(a), CY - r * Math.sin(a)]; }
  function arc(v0, v1, r) {
    var p0 = pt(v0, r), p1 = pt(v1, r);
    return 'M' + p0[0].toFixed(2) + ' ' + p0[1].toFixed(2) + ' A' + r + ' ' + r + ' 0 0 1 ' + p1[0].toFixed(2) + ' ' + p1[1].toFixed(2);
  }
  var needle;
  (function drawGauge() {
    var S = el.gauge;
    [[0, LOW, '#C9915C'], [LOW, HIGH, '#7DB04B'], [HIGH, 100, '#4C9AD6']].forEach(function (b) {
      S.appendChild(AQ.svgEl('path', { d: arc(b[0], b[1], R), fill: 'none', stroke: b[2], 'stroke-width': 24 }));
    });
    [[0, '০'], [LOW, AQ.num(LOW)], [HIGH, AQ.num(HIGH)], [100, '১০০']].forEach(function (t) {
      var a = pt(t[0], R + 16), b = pt(t[0], R + 3), c = pt(t[0], R - 14);
      if (t[0] === LOW || t[0] === HIGH) S.appendChild(AQ.svgEl('line', { x1: c[0], y1: c[1], x2: b[0] + (b[0] - c[0]) * .2, y2: b[1] + (b[1] - c[1]) * .2, stroke: '#0F3D3E', 'stroke-width': 3 }));
      var end = t[0] === 0 || t[0] === 100;
      var tx = AQ.svgEl('text', { x: end ? pt(t[0], R)[0] : a[0], y: end ? CY + 22 : a[1] + 5, 'text-anchor': 'middle', 'font-size': 15, 'font-weight': 600, fill: '#0F2F31', 'font-family': 'var(--f-body)' });
      tx.textContent = t[1];
      S.appendChild(tx);
    });
    needle = AQ.svgEl('g', { 'class': 'gauge-needle' });
    needle.appendChild(AQ.svgEl('line', { x1: CX, y1: CY, x2: CX, y2: CY - R + 14, stroke: '#0F3D3E', 'stroke-width': 5, 'stroke-linecap': 'round' }));
    needle.appendChild(AQ.svgEl('circle', { cx: CX, cy: CY, r: 9, fill: '#0F3D3E' }));
    S.appendChild(needle);
    setNeedle(0, true);
  })();
  function setNeedle(v, instant) {
    var deg = -90 + Math.max(0, Math.min(100, v)) * 1.8;
    if (instant) needle.style.transition = 'none';
    needle.style.transform = 'rotate(' + deg.toFixed(1) + 'deg)';
    if (instant) { void needle.getBoundingClientRect(); needle.style.transition = ''; }
  }

  /* ---------- ছবি/লেখা আপডেট ---------- */
  var PUMP_TXT = { on: 'চালু', off: 'বন্ধ', lockout: 'লকআউট (আনুমানিক)' };

  function setBanner(kind, text) {
    el.banner.setAttribute('data-mode', kind);
    el.bannerTxt.textContent = text;
  }

  function render() {
    var s = state.snap;
    if (!s || s.moisture === null || s.moisture === undefined) {
      el.gval.textContent = '–';
      setNeedle(0);
      el.gauge.setAttribute('aria-label', 'আর্দ্রতার গজ, এখনো কোনো মান আসেনি');
      el.pump.setAttribute('data-state', 'off'); el.pumpTxt.textContent = '–';
      el.dev.textContent = '';
      renderChart(null); renderForecast(s);
      renderActive(s);
      return;
    }
    el.gval.textContent = AQ.num(s.moisture, 1);
    setNeedle(s.moisture);
    el.gauge.setAttribute('aria-label', 'আর্দ্রতার গজ, এখন ' + AQ.num(s.moisture, 1) + ' শতাংশ');
    el.pump.setAttribute('data-state', s.pump_state);
    el.pumpTxt.textContent = PUMP_TXT[s.pump_state] || '–';
    el.dev.textContent = s.device ? 'ডিভাইস: ' + s.device : '';
    renderChart(s); renderForecast(s); renderActive(s);
    tickTime();
  }

  function tickTime() {
    var s = state.snap;
    if (!s || !s.last_seen) { el.last.textContent = '–'; return; }
    var age = (s.server_time - s.last_seen) + (Date.now() - state.snapAt) / 1000;
    el.last.textContent = AQ.ago(age);
    if (state.mode === 'live') {
      if (age > 300) setBanner('stale', 'সার্ভার যুক্ত আছে, কিন্তু শেষ তথ্য ' + AQ.ago(age) + ' এসেছে। ESP32 বন্ধ বা WiFi-তে সমস্যা থাকতে পারে, ওটা চালু ও নেটওয়ার্ক দেখুন।');
      else setBanner('live', 'সার্ভারের সাথে যুক্ত, লাইভ তথ্য দেখাচ্ছে।');
    }
  }
  setInterval(tickTime, 1000);

  /* ইতিহাস গ্রাফ */
  function renderChart(s) {
    var S = el.hist; S.innerHTML = '';
    var X0 = 46, X1 = 540, Y0 = 16, Y1 = 236;
    function y(v) { return Y1 - (v / 100) * (Y1 - Y0); }
    var hist = s && s.history && s.history.length >= 2 ? s.history : (s && s.recent ? s.recent : []);
    var usingRaw = !(s && s.history && s.history.length >= 2);
    if (!s || !hist.length) {
      var t = AQ.svgEl('text', { x: 280, y: 130, 'text-anchor': 'middle', 'font-size': 15 });
      t.textContent = 'এখনো গ্রাফ আঁকার মতো তথ্য আসেনি।';
      S.appendChild(t);
      el.chartNote.textContent = '';
      return;
    }
    var now = s.server_time;
    var fc = s.forecast && s.forecast.ready ? s.forecast : null;
    var tmin = Math.max(hist[0].t, now - 48 * 3600);
    if (now - tmin < 3600) tmin = now - 3600;
    var tmax = fc ? now + 24 * 3600 : now + (now - tmin) * 0.04;
    function x(tt) { return X0 + (tt - tmin) / (tmax - tmin) * (X1 - X0); }

    S.appendChild(AQ.svgEl('rect', { x: X0, y: y(HIGH), width: X1 - X0, height: y(LOW) - y(HIGH), fill: '#7DB04B', opacity: .16 }));
    [[LOW, '#8C5A34'], [HIGH, '#2272B5']].forEach(function (l) {
      S.appendChild(AQ.svgEl('line', { x1: X0, x2: X1, y1: y(l[0]), y2: y(l[0]), stroke: l[1], 'stroke-width': 1.5, 'stroke-dasharray': '6 5' }));
    });
    [0, LOW, HIGH, 100].forEach(function (v) {
      var tx = AQ.svgEl('text', { x: X0 - 8, y: y(v) + 4, 'text-anchor': 'end' });
      tx.textContent = AQ.num(v) + '%'; S.appendChild(tx);
    });
    S.appendChild(AQ.svgEl('line', { x1: X0, x2: X0, y1: Y0, y2: Y1, stroke: '#0F3D3E', 'stroke-width': 1.5, opacity: .5 }));
    S.appendChild(AQ.svgEl('line', { x1: X0, x2: X1, y1: Y1, y2: Y1, stroke: '#0F3D3E', 'stroke-width': 1.5, opacity: .5 }));

    // সময়ের দাগ
    var span = (tmax - tmin) / 3600, ticks = [];
    [-48, -24, 0, 24].forEach(function (h) { if (now + h * 3600 >= tmin && now + h * 3600 <= tmax + 1) ticks.push(h); });
    if (ticks.length < 2) ticks = [0];
    ticks.forEach(function (h) {
      var tx = x(now + h * 3600);
      S.appendChild(AQ.svgEl('line', { x1: tx, x2: tx, y1: Y1, y2: Y1 + 5, stroke: '#0F3D3E', opacity: .5 }));
      var lab = AQ.svgEl('text', { x: tx, y: Y1 + 20, 'text-anchor': tx > X1 - 30 ? 'end' : (tx < X0 + 30 ? 'start' : 'middle') });
      lab.textContent = h === 0 ? 'এখন' : AQ.num(Math.abs(h)) + ' ঘণ্টা ' + (h < 0 ? 'আগে' : 'পরে');
      S.appendChild(lab);
    });
    // এখন-রেখা
    if (fc) S.appendChild(AQ.svgEl('line', { x1: x(now), x2: x(now), y1: Y0, y2: Y1, stroke: '#0F3D3E', 'stroke-width': 1, 'stroke-dasharray': '2 4', opacity: .6 }));

    var pts = hist.filter(function (p) { return p.t >= tmin; });
    var d = pts.map(function (p, i) { return (i ? 'L' : 'M') + x(p.t).toFixed(1) + ' ' + y(p.m).toFixed(1); }).join('');
    S.appendChild(AQ.svgEl('path', { d: d, fill: 'none', stroke: '#0F3D3E', 'stroke-width': 3, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }));
    var lastP = pts[pts.length - 1];
    S.appendChild(AQ.svgEl('circle', { cx: x(lastP.t), cy: y(lastP.m), r: 5, fill: '#0F3D3E' }));

    if (fc) {
      var base = fc.base || now;
      var fd = 'M' + x(lastP.t).toFixed(1) + ' ' + y(lastP.m).toFixed(1);
      fc.points.forEach(function (p) { fd += 'L' + x(base + p.h * 3600).toFixed(1) + ' ' + y(p.m).toFixed(1); });
      S.appendChild(AQ.svgEl('path', { d: fd, fill: 'none', stroke: '#2272B5', 'stroke-width': 3, 'stroke-dasharray': '2 7', 'stroke-linecap': 'round' }));
      fc.points.forEach(function (p) { S.appendChild(AQ.svgEl('circle', { cx: x(base + p.h * 3600), cy: y(p.m), r: 4, fill: '#fff', stroke: '#2272B5', 'stroke-width': 2 })); });
    }
    el.chartNote.textContent = (usingRaw ? 'ঘণ্টাভিত্তিক গড় এখনো জমেনি, তাই সাম্প্রতিক সরাসরি পাঠ দেখানো হচ্ছে। ' : 'কালো রেখা: ঘণ্টাভিত্তিক গড় আর্দ্রতা। ') +
      (fc ? 'নীল ডটেড রেখা: পূর্বাভাস।' : '') + (s.demo ? ' এটি ডেমো ডেটা।' : '');
  }

  /* পূর্বাভাস */
  var HZS = [2, 4, 6, 12, 24];
  function renderForecast(s) {
    var tb = el.fcBody; tb.innerHTML = '';
    var fc = s && s.forecast;
    function addRow(h, txt) {
      var tr = document.createElement('tr');
      var a = document.createElement('td'), b = document.createElement('td');
      a.textContent = AQ.num(h) + ' ঘণ্টা পরে'; b.textContent = txt;
      tr.appendChild(a); tr.appendChild(b); tb.appendChild(tr);
    }
    if (!s || !fc) { el.dry.textContent = 'পূর্বাভাসের জন্য আগে সেন্সরের তথ্য আসতে হবে।'; HZS.forEach(function (h) { addRow(h, '–'); }); el.fcNote.textContent = ''; return; }
    if (!fc.ready) {
      el.dry.textContent = fc.message || 'পূর্বাভাস এখনো প্রস্তুত নয়।';
      HZS.forEach(function (h) { addRow(h, '–'); });
      el.fcNote.textContent = fc.reason === 'collecting' ? 'পূর্বাভাসের জন্য টানা ২৫ ঘণ্টার ইতিহাস লাগে। ইতিহাসে ফাঁক পড়লে গণনা নতুন করে শুরু হয়।' : '';
      return;
    }
    var map = {}; fc.points.forEach(function (p) { map[p.h] = p.m; });
    HZS.forEach(function (h) { addRow(h, map[h] === undefined ? '–' : AQ.num(map[h], 1) + '%'); });
    var dr = fc.dry || {};
    if (dr.state === 'now') el.dry.textContent = 'মাটি এখনই ' + AQ.num(LOW) + '%-এর নিচে।';
    else if (dr.state === 'within') el.dry.textContent = 'প্রায় ' + AQ.num(Math.round(dr.hours * 2) / 2, 1) + ' ঘণ্টায় ' + AQ.num(LOW) + '%-এর নিচে নামবে।';
    else el.dry.textContent = 'পরের ১২ ঘণ্টার মধ্যে ' + AQ.num(LOW) + '%-এর নিচে নামার আভাস নেই।';
    el.fcNote.textContent = s.demo ? 'এটি ডেমো পূর্বাভাস, মডেলের ফল নয়।' : 'পূর্বাভাস সর্বশেষ সম্পূর্ণ ঘণ্টার গড় ধরে করা, তাই কয়েক মিনিট পুরনো হতে পারে। প্রশিক্ষণ আমেরিকার ডেটায়, তাই মাঠে বসানোর আগে নিজের সেন্সরের ডেটায় যাচাই দরকার।';
  }

  function renderActive(s) {
    var m = s && s.mode;
    if (!m || m.mode === 'auto') { el.active.textContent = ''; return; }
    if (m.mode === 'on') el.active.textContent = m.pending ? 'চলমান নির্দেশ: ম্যানুয়াল চালু, ESP32-র পরের অনুরোধের অপেক্ষায় আছে।' : 'চলমান নির্দেশ: ম্যানুয়াল চালু, বাকি ' + AQ.dur(m.seconds_left || 0) + '।';
    else el.active.textContent = 'চলমান নির্দেশ: পাম্প বন্ধ রাখা হচ্ছে, বাকি ' + AQ.dur(m.seconds_left || 0) + '।';
  }

  /* ---------- লাইভ সার্ভার ---------- */
  function fetchJSON(url, opts, ms) {
    var ctl = new AbortController(); var to = setTimeout(function () { ctl.abort(); }, ms || 3500);
    opts = opts || {}; opts.signal = ctl.signal;
    return fetch(url, opts).then(function (r) {
      clearTimeout(to);
      return r.json().catch(function () { return {}; }).then(function (j) { return { status: r.status, ok: r.ok, body: j }; });
    }, function (e) { clearTimeout(to); throw e; });
  }

  function onLive(body) {
    state.fails = 0;
    if (state.mode !== 'live') { stopDemo(); state.mode = 'live'; }
    state.snap = body; state.snapAt = Date.now();
    if (!body.has_data) {
      setBanner('live', 'সার্ভার চালু আছে, কিন্তু ESP32 থেকে এখনো কোনো তথ্য আসেনি। ESP32-র serverUrl ও WiFi মিলিয়ে দেখুন।');
    } else {
      setBanner('live', 'সার্ভারের সাথে যুক্ত, লাইভ তথ্য দেখাচ্ছে।');
    }
    render();
    AQ.emit('status', { live: true, moisture: body.moisture });
  }

  function poll() {
    clearTimeout(pollTimer);
    if (FILE_NO_SERVER) { goDemo(); return; }
    fetchJSON(BASE + '/api/status').then(function (r) {
      if (r.ok && r.body && r.body.ok) onLive(r.body); else throw new Error('bad');
    }).catch(function () {
      state.fails++;
      if (state.fails >= 2 || state.mode === 'connecting') goDemo();
    }).then(function () {
      pollTimer = setTimeout(poll, state.mode === 'demo' ? POLL * 3 : POLL);
    });
  }

  /* ---------- ডেমো মোড (সিমুলেটেড ডেটা) ---------- */
  var sim = null, simTimer = null;
  function initSim() {
    var now = Math.floor(Date.now() / 1000), m = 52, hist = [];
    // গত ৪৮ ঘণ্টার বানানো ঘণ্টাভিত্তিক ইতিহাস: শুকাতে শুকাতে ৩০-এর কাছে, পাম্পে উঠে, আবার শুকায়
    for (var h = 48; h >= 1; h--) {
      var phase = (48 - h) % 22;
      m = phase === 0 ? 58 : m - (0.9 + 0.5 * Math.sin((48 - h) / 3));
      hist.push({ t: now - h * 3600, m: Math.max(26, Math.min(70, m)) });
    }
    sim = { m: hist[hist.length - 1].m - 0.6, pumpOn: false, onTicks: 0, lock: 0, hist: hist, mode: 'auto', until: 0, t0: now, lastSeen: now };
  }
  function simStep() {
    var s = sim, now = Math.floor(Date.now() / 1000);
    var forcedOn = s.mode === 'on' && now < s.until, forcedOff = s.mode === 'hold_off' && now < s.until;
    if (s.mode !== 'auto' && now >= s.until) s.mode = 'auto';
    var want;
    if (s.m >= 80) want = false;
    else if (forcedOn) want = true;
    else if (forcedOff) want = false;
    else if (s.m < LOW) want = true;
    else if (s.m > HIGH) want = false;
    else want = s.pumpOn && s.m < 48;
    if (s.lock > 0) { s.lock--; want = false; }
    if (want && !s.pumpOn) { s.pumpOn = true; s.onTicks = 0; }
    else if (!want && s.pumpOn) { s.pumpOn = false; }
    if (s.pumpOn) { s.onTicks++; s.m += 1.3; if (s.onTicks >= 30) { s.pumpOn = false; s.lock = 10; } }
    else s.m -= 0.12 + Math.random() * 0.05;
    s.m = Math.max(5, Math.min(95, s.m));
    s.lastSeen = now;
    var shown = s.pumpOn ? 'on' : (s.lock > 0 ? 'lockout' : 'off');
    // বানানো পূর্বাভাস: শুকানোর হার ধরে সরল রেখা + হালকা বক্রতা
    var rate = s.pumpOn ? 0 : 0.9, pts = [], f = null;
    HZS.forEach(function (h) { pts.push({ h: h, m: Math.max(0, Math.min(100, s.m - rate * h * (1 - h / 80))) }); });
    var dry = { state: 'none', hours: null };
    if (s.m < LOW) dry = { state: 'now', hours: 0 };
    else {
      var prev = { h: 0, m: s.m };
      for (var i = 0; i < 4; i++) {
        var p = pts[i];
        if (p.m < LOW) { dry = { state: 'within', hours: prev.h + (prev.m - LOW) / (prev.m - p.m) * (p.h - prev.h) }; break; }
        prev = p;
      }
    }
    f = { ready: true, have_hours: 25, need_hours: 25, base: now, points: pts, dry: dry };
    var left = s.mode === 'auto' ? null : Math.max(0, s.until - now);
    state.snap = {
      ok: true, demo: true, server_time: now, device: 'ডেমো ডিভাইস (নকল)', has_data: true, moisture: Math.round(s.m * 10) / 10,
      pump_reported: s.pumpOn ? 1 : 0, pump_state: shown, last_seen: now,
      mode: { mode: s.mode, seconds_left: left, pending: false },
      history: s.hist.concat([{ t: now, m: s.m }]), recent: [], forecast: f
    };
    state.snapAt = Date.now();
    render();
    AQ.emit('status', { live: false, moisture: s.m });
  }
  function goDemo() {
    if (state.mode === 'demo') return;
    state.mode = 'demo';
    if (!sim) initSim();
    setBanner('demo', 'ডেমো মোড, সার্ভার সংযুক্ত নয়। এখানকার সব সংখ্যা সিমুলেটেড, সত্যিকারের পাঠ নয়।' +
      (FILE_NO_SERVER ? ' পেজটি ফাইল থেকে খোলা হয়েছে; লাইভ তথ্য চাইলে Flask সার্ভার চালিয়ে তার ঠিকানা থেকে সাইটটি খুলুন।' : ' সার্ভার চালু হলে নিজে থেকেই লাইভে ফিরবে।'));
    clearInterval(simTimer);
    simStep(); simTimer = setInterval(simStep, 2000);
  }
  function stopDemo() { clearInterval(simTimer); simTimer = null; }

  /* ---------- নিয়ন্ত্রণ ---------- */
  var BTN = { auto: 'অটো মোডে ফিরুন', on: 'পাম্প চালু করুন', hold_off: 'পাম্প বন্ধ রাখুন' };
  function curMode() { return el.form.querySelector('input[name=mode]:checked').value; }
  function syncForm() {
    var m = curMode();
    el.durOn.hidden = m !== 'on'; el.durOff.hidden = m !== 'hold_off';
    el.btn.textContent = BTN[m];
    hideConfirm();
  }
  function setMsg(text, kind) { el.msg.textContent = text; el.msg.setAttribute('data-kind', kind || ''); }
  function hideConfirm() { el.confirm.hidden = true; }

  el.form.addEventListener('change', function (e) { if (e.target.name === 'mode' || e.target === el.secSel || e.target === el.holdSel) syncForm(); });
  el.token.addEventListener('input', function () { state.token = el.token.value; });

  function describe(m, sec) {
    if (m === 'on') return 'পাম্প ' + AQ.dur(sec) + ' চালু রাখার অনুরোধ পাঠানো হবে।';
    if (m === 'hold_off') return 'পাম্প ' + AQ.dur(sec) + ' বন্ধ রাখার অনুরোধ পাঠানো হবে।';
    return 'অটো মোডে ফিরে যাওয়ার অনুরোধ পাঠানো হবে। AI ও থ্রেশহোল্ড আবার সিদ্ধান্ত নেবে।';
  }

  el.form.addEventListener('submit', function (e) {
    e.preventDefault();
    var m = curMode(), sec = m === 'on' ? +el.secSel.value : (m === 'hold_off' ? +el.holdSel.value : 0);
    setMsg('', '');
    if (state.mode === 'live' && !el.token.value.trim()) {
      setMsg('টোকেন বসানো হয়নি। server/.env ফাইলের CONTROL_TOKEN-এর মান উপরের ঘরে বসিয়ে আবার চাপুন।', 'err');
      el.token.focus(); return;
    }
    state.pending = { mode: m, seconds: sec };
    el.cfTxt.textContent = (state.mode === 'demo' ? 'ডেমো মোড: শুধু নকল পাম্প বদলাবে। ' : '') + describe(m, sec);
    el.confirm.hidden = false;
    el.cfYes.focus();
  });
  el.cfNo.addEventListener('click', function () { hideConfirm(); state.pending = null; el.btn.focus(); setMsg('বাতিল করা হয়েছে, কিছু পাঠানো হয়নি।', ''); });

  el.cfYes.addEventListener('click', function () {
    var p = state.pending; if (!p) return;
    hideConfirm();
    if (state.mode === 'demo') {
      var now = Math.floor(Date.now() / 1000);
      sim.mode = p.mode; sim.until = now + p.seconds;
      simStep();
      setMsg(p.mode === 'auto' ? 'ডেমো মোড: অটো মোডে ফেরা হয়েছে। আসল পাম্পে কিছু যায়নি।' : 'ডেমো মোড: নকল পাম্পে নির্দেশ পৌঁছেছে। আসল পাম্পে কিছু যায়নি।', 'ok');
      return;
    }
    el.btn.disabled = true;
    var body = { mode: p.mode }; if (p.mode !== 'auto') body.seconds = p.seconds;
    fetchJSON(BASE + '/api/control', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Control-Token': el.token.value.trim() }, body: JSON.stringify(body)
    }, 6000).then(function (r) {
      var b = r.body || {};
      if (r.ok && b.ok) { setMsg(b.message || 'নির্দেশ সার্ভারে জমা হয়েছে।', 'ok'); poll(); return; }
      if (r.status === 401 || r.status === 403) setMsg('টোকেন মেলেনি, তাই কিছু পাঠানো হয়নি। server/.env-এর CONTROL_TOKEN-এর সাথে মিলিয়ে আবার বসান।', 'err');
      else if (r.status === 429) setMsg('অনেকবার ভুল টোকেন দেওয়া হয়েছে। ' + AQ.dur(b.retry_after || 60) + ' পরে সঠিক টোকেন দিয়ে আবার চেষ্টা করুন।', 'err');
      else if (r.status === 503) setMsg('সার্ভারে CONTROL_TOKEN সেট করা নেই, তাই নিয়ন্ত্রণ বন্ধ। server/.env-এ টোকেন বসিয়ে সার্ভার আবার চালু করুন।', 'err');
      else if (r.status === 400 && b.message) setMsg(b.message, 'err');
      else setMsg('সার্ভার সমস্যা জানিয়েছে (কোড ' + AQ.num(r.status) + ')। কিছুক্ষণ পরে আবার চেষ্টা করুন; না হলে সার্ভারের লগ দেখুন।', 'err');
    }).catch(function () {
      setMsg('সার্ভারে পৌঁছানো যায়নি, কিছু পাঠানো হয়নি। সার্ভার চালু আছে কি না ও একই নেটওয়ার্কে আছেন কি না দেখে আবার চেষ্টা করুন।', 'err');
    }).then(function () { el.btn.disabled = false; });
  });

  syncForm();
  setBanner('connecting', 'সার্ভারের সাথে যোগাযোগ করা হচ্ছে…');
  poll();
})();

/* ফুটারে Kaggle লাইসেন্সের লাইন (config.js-এ বসালে দেখাবে) */
(function () {
  var c = (window.AQUA_CONFIG || {}).CREDITS || {}, s = document.getElementById('kaggleLic');
  if (s && c.kaggleLicense) s.textContent = ' লাইসেন্স: ' + c.kaggleLicense + '।';
})();
