/* AquaSense AI — গতিশীল প্রভাব (fx.js)
   util.js-এর পরে, বাকি স্ক্রিপ্টের আগে লোড হয়, যাতে AQ.on('status') কোনো ঘটনা না হারায়।
   যা করে: স্ক্রল প্রগ্রেস, চলমান নেভ, হিরোতে জলের বুদবুদ ও ঢেউ, শব্দ ধরে ধরে শিরোনাম,
   স্ক্রলে ভেসে ওঠা, সংখ্যা গোনা, ঢেউয়ের বিভাজক, কার্ডের 3D ঝোঁক, ক্লিকে জলের বৃত্ত।
   prefers-reduced-motion চালু থাকলে সবকিছু স্থির থাকে। কিছু ভেঙে গেলে পেজ আগের মতোই কাজ করে। */
(function () {
  'use strict';
  var doc = document, root = doc.documentElement;
  var reduced = AQ.reduced();
  var hasIO = 'IntersectionObserver' in window;
  var BN = '০১২৩৪৫৬৭৮৯';

  function $(s, c) { return (c || doc).querySelector(s); }
  function $$(s, c) { return Array.prototype.slice.call((c || doc).querySelectorAll(s)); }
  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
  function raf(fn) { var t = false; return function () { if (t) return; t = true; requestAnimationFrame(function () { t = false; fn(); }); }; }

  /* ---------- সংখ্যা গড়িয়ে গড়িয়ে বদলানো (ক্যালকুলেটর, হিরো-চিপ ও সংখ্যা-গোনায় ব্যবহার) ---------- */
  function tween(el, to, digits, ms) {
    if (!el) return;
    digits = digits || 0;
    var from = typeof el._v === 'number' ? el._v : 0;
    el._v = to;
    if (reduced || from === to) { el.textContent = AQ.num(to, digits); return; }
    var t0 = performance.now(); ms = ms || 900;
    cancelAnimationFrame(el._raf);
    (function step(now) {
      var p = clamp((now - t0) / ms, 0, 1), e = 1 - Math.pow(1 - p, 4);
      el.textContent = AQ.num(from + (to - from) * e, digits);
      if (p < 1) el._raf = requestAnimationFrame(step); else el.textContent = AQ.num(to, digits);
    })(t0);
  }
  AQ.tween = tween;

  /* ---------- নিচের কোণে "উপরে যান" বোতাম ---------- */
  var toTop = doc.createElement('button');
  toTop.type = 'button'; toTop.className = 'to-top'; toTop.setAttribute('aria-label', 'পেজের উপরে যান');
  toTop.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5M5 12l7-7 7 7"/></svg>';
  toTop.addEventListener('click', function () { window.scrollTo({ top: 0, behavior: reduced ? 'auto' : 'smooth' }); });
  doc.body.appendChild(toTop);

  /* ---------- স্ক্রল প্রগ্রেস + হেডার ---------- */
  var prog = $('.progress'), top = $('.top');
  var onScroll = raf(function () {
    var max = root.scrollHeight - window.innerHeight;
    if (prog) prog.style.transform = 'scaleX(' + (max > 0 ? clamp(window.scrollY / max, 0, 1) : 0).toFixed(4) + ')';
    if (top) top.classList.toggle('is-scrolled', window.scrollY > 30);
    toTop.classList.toggle('show', window.scrollY > 700);
  });
  window.addEventListener('scroll', onScroll, { passive: true });
  window.addEventListener('resize', onScroll);
  onScroll();

  /* ---------- যে অংশে আছি, নেভে সেটা জ্বলে ---------- */
  if (hasIO) {
    var links = $$('.top nav a'), map = {};
    links.forEach(function (a) { var id = (a.getAttribute('href') || '').slice(1); var s = id && doc.getElementById(id); if (s) map[id] = a; });
    var spy = new IntersectionObserver(function (es) {
      es.forEach(function (e) {
        if (!e.isIntersecting) return;
        links.forEach(function (a) { a.classList.remove('is-active'); a.removeAttribute('aria-current'); });
        var a = map[e.target.id];
        if (a) { a.classList.add('is-active'); a.setAttribute('aria-current', 'true'); a.scrollIntoView && a.scrollIntoView({ block: 'nearest', inline: 'center', behavior: reduced ? 'auto' : 'smooth' }); }
      });
    }, { rootMargin: '-45% 0px -50% 0px' });
    Object.keys(map).forEach(function (id) { spy.observe(doc.getElementById(id)); });
  }

  /* ---------- ঢেউয়ের বিভাজক ---------- */
  function wavePath(amp, periods, phase, base) {
    var d = 'M0 100 L0 ' + base, W = 2880, step = 24;
    for (var x = 0; x <= W; x += step) d += ' L' + x + ' ' + (base + amp * Math.sin(2 * Math.PI * periods * x / 1440 + phase)).toFixed(1);
    return d + ' L' + W + ' 100 Z';
  }
  function addWave(parent, where, fill) {
    if (!parent) return;
    var ns = 'http://www.w3.org/2000/svg';
    var w = doc.createElement('div'); w.className = 'wave ' + where; w.setAttribute('aria-hidden', 'true');
    var svg = doc.createElementNS(ns, 'svg'); svg.setAttribute('viewBox', '0 0 2880 100'); svg.setAttribute('preserveAspectRatio', 'none');
    [['wc', 24, 1, 0, 52], ['wb', 18, 2, 1.7, 62], ['wa', 13, 3, 3.1, 74]].forEach(function (c) {
      var p = doc.createElementNS(ns, 'path'); p.setAttribute('class', c[0]); p.setAttribute('d', wavePath(c[1], c[2], c[3], c[4])); p.setAttribute('fill', fill); svg.appendChild(p);
    });
    w.appendChild(svg); parent.appendChild(w);
  }
  addWave($('.hero-wrap'), 'at-bottom', '#0F3D3E');
  addWave($('.why'), 'at-bottom', '#EDF2F0');
  addWave($('.foot'), 'at-top', '#F8FBFA');

  /* ---------- হিরোর শিরোনাম: শব্দ ধরে ধরে ভেসে ওঠে ---------- */
  var h1 = $('.hero-text h1');
  if (h1 && !h1.querySelector('.w')) {
    var full = h1.textContent.trim(), words = full.split(/\s+/);
    h1.setAttribute('aria-label', full); h1.textContent = '';
    words.forEach(function (w, i) {
      var s = doc.createElement('span');
      s.className = 'w' + (i >= words.length - 2 ? ' hl' : '');
      s.style.setProperty('--i', i); s.setAttribute('aria-hidden', 'true');
      s.textContent = w + (i < words.length - 1 ? ' ' : '');
      h1.appendChild(s);
    });
  }

  /* ---------- ঘুরে ঘুরে আসা লক্ষ্যের লাইন ---------- */
  (function rotor() {
    var rw = $('.rotor .rw'); if (!rw) return;
    var list = (rw.getAttribute('data-words') || '').split('|').filter(Boolean);
    if (list.length < 2 || reduced) return;
    var i = 0;
    function fit() {
      var m = doc.createElement('span'); m.style.cssText = 'position:absolute;visibility:hidden;white-space:nowrap;font:inherit';
      rw.appendChild(m); var mx = 0;
      list.forEach(function (t) { m.textContent = t; mx = Math.max(mx, m.getBoundingClientRect().width); });
      rw.removeChild(m); rw.style.width = Math.ceil(mx + 2) + 'px'; rw.style.maxWidth = '100%';
    }
    (doc.fonts && doc.fonts.ready ? doc.fonts.ready : Promise.resolve()).then(fit);
    setInterval(function () {
      if (doc.hidden) return;
      i = (i + 1) % list.length;
      var old = rw.querySelector('span:not(.out)'); if (old) old.className = 'out';
      var n = doc.createElement('span'); n.className = 'in'; n.textContent = list[i]; rw.appendChild(n);
      setTimeout(function () { $$('.out', rw).forEach(function (o) { if (o.parentNode) o.parentNode.removeChild(o); }); }, 700);
    }, 2800);
  })();

  /* ---------- হিরোর লাইভ আর্দ্রতা-চিপ ---------- */
  (function chip() {
    var m = $('#heroM'), tag = $('#heroTag'), drop = $('#heroChip .drop');
    if (!m || !tag) return;
    AQ.on('status', function (d) {
      if (d.moisture === null || d.moisture === undefined || isNaN(d.moisture)) return;
      tween(m, Math.round(d.moisture * 10) / 10, 1, 1100);
      if (drop) drop.style.setProperty('--lv', clamp(d.moisture, 4, 100) + '%');
      tag.textContent = d.live ? 'লাইভ' : 'ডেমো';
      tag.setAttribute('data-live', d.live ? '1' : '0');
    });
  })();

  /* ---------- হিরো ব্যাকগ্রাউন্ড: বুদবুদ, জলের বৃত্ত, ব্লবের হালকা সরে যাওয়া ---------- */
  (function hero() {
    var wrap = $('.hero-wrap'), cv = $('#fxCanvas');
    if (!wrap || !cv || reduced || !cv.getContext) return;
    var ctx = cv.getContext('2d'), W = 0, H = 0, bubbles = [], ripples = [], running = false, last = 0, mx = -9999, my = -9999, lastRip = 0, ambient = 0;
    var blobs = $$('.blob', wrap), blobK = [-18, 26, -34];

    function mk(init) {
      return { x: Math.random() * W, y: init ? Math.random() * H : H + 24, r: 3 + Math.random() * 11, vy: .12 + Math.random() * .45, ph: Math.random() * 6.28, sw: .4 + Math.random() * .9, g: Math.random() < .28 };
    }
    function size() {
      var dpr = Math.min(2, window.devicePixelRatio || 1);
      W = wrap.clientWidth; H = wrap.clientHeight;
      cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      var n = Math.round(Math.min(42, W / 30));
      while (bubbles.length < n) bubbles.push(mk(true));
      bubbles.length = n;
    }
    function ripple(x, y, big) { if (ripples.length < 16) ripples.push({ x: x, y: y, r: 2, a: big ? .55 : .4, v: big ? 1.5 : 1.1 }); }

    function frame(t) {
      if (!running) return;
      var dt = Math.min(40, t - last) / 16.67; last = t;
      ctx.clearRect(0, 0, W, H);
      var i, b, p;
      for (i = 0; i < bubbles.length; i++) {
        b = bubbles[i];
        b.y -= b.vy * dt * (1 + b.r / 14);
        b.x += Math.sin(t / 1000 * b.sw + b.ph) * .35 * dt;
        var dx = b.x - mx, dy = b.y - my, d2 = dx * dx + dy * dy;
        if (d2 < 9000) { var d = Math.sqrt(d2) || 1, f = (1 - d / 95) * 2.2 * dt; b.x += dx / d * f; b.y += dy / d * f; }
        if (b.y < -30) { bubbles[i] = mk(false); continue; }
        var rgb = b.g ? '91,154,46' : '34,114,181';
        var g = ctx.createRadialGradient(b.x - b.r * .35, b.y - b.r * .35, b.r * .1, b.x, b.y, b.r);
        g.addColorStop(0, 'rgba(255,255,255,.75)'); g.addColorStop(.55, 'rgba(' + rgb + ',.10)'); g.addColorStop(1, 'rgba(' + rgb + ',.32)');
        ctx.beginPath(); ctx.arc(b.x, b.y, b.r, 0, 6.2832); ctx.fillStyle = g; ctx.fill();
        ctx.lineWidth = 1.2; ctx.strokeStyle = 'rgba(' + rgb + ',.45)'; ctx.stroke();
      }
      for (i = ripples.length - 1; i >= 0; i--) {
        p = ripples[i]; p.r += p.v * dt * 1.4; p.a -= .0075 * dt;
        if (p.a <= 0) { ripples.splice(i, 1); continue; }
        ctx.beginPath(); ctx.ellipse(p.x, p.y, p.r, p.r * .42, 0, 0, 6.2832);
        ctx.lineWidth = 2; ctx.strokeStyle = 'rgba(34,114,181,' + p.a.toFixed(3) + ')'; ctx.stroke();
        ctx.beginPath(); ctx.ellipse(p.x, p.y, p.r * .62, p.r * .26, 0, 0, 6.2832);
        ctx.lineWidth = 1.2; ctx.strokeStyle = 'rgba(91,154,46,' + (p.a * .7).toFixed(3) + ')'; ctx.stroke();
      }
      if (t - ambient > 1700) { ambient = t; ripple(40 + Math.random() * (W - 80), H * (.2 + Math.random() * .7)); }
      requestAnimationFrame(frame);
    }
    function start() { if (running || doc.hidden) return; running = true; last = performance.now(); requestAnimationFrame(frame); }
    function stop() { running = false; }

    size();
    var rt; window.addEventListener('resize', function () { clearTimeout(rt); rt = setTimeout(size, 150); });
    if (hasIO) new IntersectionObserver(function (es) { es[0].isIntersecting ? start() : stop(); }).observe(wrap);
    else start();
    doc.addEventListener('visibilitychange', function () { doc.hidden ? stop() : start(); });

    var pend = false, px = 0, py = 0;
    wrap.addEventListener('pointermove', function (e) {
      var r = wrap.getBoundingClientRect(); mx = e.clientX - r.left; my = e.clientY - r.top; px = mx / r.width - .5; py = my / r.height - .5;
      var n = performance.now(); if (n - lastRip > 150) { lastRip = n; ripple(mx, my); }
      if (!pend) { pend = true; requestAnimationFrame(function () { pend = false; blobs.forEach(function (b, i) { b.style.setProperty('--px', (px * blobK[i % 3]).toFixed(1) + 'px'); b.style.setProperty('--py', (py * blobK[i % 3]).toFixed(1) + 'px'); }); }); }
    });
    wrap.addEventListener('pointerleave', function () { mx = my = -9999; });
    wrap.addEventListener('pointerdown', function (e) { var r = wrap.getBoundingClientRect(); ripple(e.clientX - r.left, e.clientY - r.top, true); });
  })();

  /* ---------- "কেন জরুরি"-র সংখ্যা: শূন্য থেকে গুনে গুনে ওঠে ---------- */
  function prepCount(dt) {
    var orig = dt.textContent, parts = orig.split(/([০-৯]+)/), live = doc.createElement('span');
    live.setAttribute('aria-hidden', 'true');
    var nums = [];
    parts.forEach(function (p) {
      if (/^[০-৯]+$/.test(p)) {
        var s = doc.createElement('span'); s.textContent = AQ.bn(0); live.appendChild(s);
        nums.push({ el: s, to: parseInt(p.replace(/[০-৯]/g, function (d) { return BN.indexOf(d); }), 10), final: p });
      } else live.appendChild(doc.createTextNode(p));
    });
    var sr = doc.createElement('span'); sr.className = 'sr'; sr.textContent = orig;
    dt.textContent = ''; dt.appendChild(live); dt.appendChild(sr);
    return function run() {
      nums.forEach(function (n, i) {
        var t0 = performance.now() + i * 160, ms = 1700;
        (function step(now) {
          var p = clamp((now - t0) / ms, 0, 1), e = 1 - Math.pow(1 - p, 4);
          n.el.textContent = p >= 1 ? n.final : AQ.bn(Math.round(n.to * e));
          if (p < 1) requestAnimationFrame(step);
        })(performance.now());
      });
    };
  }

  /* ---------- কার্ডের 3D ঝোঁক (শুধু মাউসওয়ালা ডিভাইসে) ---------- */
  function tiltify(el) {
    el.classList.add('tilt');
    el.addEventListener('pointermove', function (e) {
      var r = el.getBoundingClientRect(), x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
      el.style.setProperty('--rx', ((.5 - y) * 12).toFixed(2) + 'deg'); el.style.setProperty('--ry', ((x - .5) * 14).toFixed(2) + 'deg');
    });
    el.addEventListener('pointerleave', function () { el.style.setProperty('--rx', '0deg'); el.style.setProperty('--ry', '0deg'); });
  }
  if (!reduced && window.matchMedia && window.matchMedia('(hover:hover) and (pointer:fine)').matches) {
    $$('.people li').forEach(tiltify);
  }

  /* ---------- ক্যালকুলেটরের সঞ্চয়-বার ---------- */
  (function saver() {
    var rate = $('#cRate'), bar = $('.saver'), txt = $('#saverTxt');
    if (!rate || !bar) return;
    function up() { bar.style.setProperty('--r', rate.value + '%'); if (txt) txt.textContent = AQ.num(rate.value) + '%'; }
    rate.addEventListener('input', up); up();
  })();

  /* ---------- ড্যাশবোর্ডের সংখ্যা বদলালে একটু লাফায় ---------- */
  (function bump() {
    var gv = $('#gaugeVal'), box = gv && gv.parentNode;
    if (!gv || !box || !window.MutationObserver || reduced) return;
    new MutationObserver(function () {
      box.classList.remove('bump'); void box.offsetWidth; box.classList.add('bump');
    }).observe(gv, { childList: true, characterData: true, subtree: true });
  })();

  /* ---------- ক্লিকে জলের বৃত্ত ---------- */
  if (!reduced) {
    doc.addEventListener('pointerdown', function (e) {
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      var r = doc.createElement('span'); r.className = 'ripple'; r.style.left = e.clientX + 'px'; r.style.top = e.clientY + 'px';
      doc.body.appendChild(r); setTimeout(function () { if (r.parentNode) r.parentNode.removeChild(r); }, 950);
    }, { passive: true });
  }

  /* ---------- স্ক্রলে ভেসে ওঠা (সবার শেষে, কারণ এটাই লুকানোর কাজ করে) ---------- */
  if (!hasIO) return;   // পুরনো ব্রাউজারে সবকিছু সাধারণভাবে দেখা যাবে
  root.classList.add('fx-on');

  var seen = [];
  function reg(sel, variant, step) {
    $$(sel).forEach(function (el, i) {
      if (seen.indexOf(el) > -1) return; seen.push(el);
      el.classList.add('rv'); if (variant) el.classList.add(variant);
      el.style.setProperty('--d', Math.min(i, 5) * (step || 0));
    });
  }
  reg('.hero-text > :not(h1)', '', 110);
  reg('.hero .player', 'rv-z', 0);
  reg('.why-main > h2, .why-lead', '', 80);
  reg('.fact', '', 110);
  reg('.caveat', '', 0);
  reg('.why-fig', 'rv-r', 0);
  reg('.how h2, .how .sec-lead', '', 70);
  reg('.pstep', '', 120);
  reg('.pipe-actions', '', 0);
  reg('.mapsec h2, .mapsec .sec-lead, .maptabs', '', 70);
  reg('.map-box', 'rv-l', 0);
  reg('.map-panel', 'rv-r', 120);
  reg('.map-note', '', 0);
  reg('.dash h2, .banner', '', 70);
  reg('.dash-box', 'rv-z', 0);
  reg('.calc h2, .calc .sec-lead', '', 70);
  reg('.calc-form', '', 0);
  reg('.calc-out', 'rv-r', 100);
  reg('.ai h2, .ai .sec-lead, .ai-grid > div > h3, .ai-grid > div > p, .limits', '', 60);
  reg('.ai-fig', 'rv-r', 100);
  reg('.team h2, .team .sec-lead', '', 70);
  reg('.foot .wrap > *', '', 60);
  $$('.wrap h2').forEach(function (h) { if (!h.classList.contains('rv')) { h.classList.add('rv'); } });

  /* সংখ্যা-গোনা ও ছোট হুক */
  if (!reduced) $$('.fact dt').forEach(function (dt) { var f = dt.closest('.fact'); if (f) f._onIn = prepCount(dt); });
  var people = $('.people');
  if (people) {
    $$('li', people).forEach(function (li, i) { li.style.setProperty('--k', i); });
    people.classList.add('rv-group');
  }

  var io = new IntersectionObserver(function (es) {
    es.forEach(function (e) {
      if (!e.isIntersecting) return;
      var el = e.target; io.unobserve(el);
      el.classList.add('in');
      if (el._onIn) { el._onIn(); el._onIn = null; }
    });
  }, { threshold: .12, rootMargin: '0px 0px -6% 0px' });
  $$('.rv, .people').forEach(function (el) { io.observe(el); });

  /* মানচিত্রের বিভাগগুলো একে একে ভেসে ওঠে */
  var mapsec = $('.mapsec');
  if (mapsec) {
    var mo = new IntersectionObserver(function (es) {
      if (!es[0].isIntersecting) return; mo.disconnect();
      $$('.dv', mapsec).forEach(function (g, i) { g.style.setProperty('--i', i); });
      mapsec.classList.add('in');
    }, { threshold: .25 });
    mo.observe($('.map-box', mapsec) || mapsec);
  }

  /* পাইপলাইন: চোখের সামনে এলে নিজেই একবার চলে */
  var pipe = $('#pipe'), go = $('#pipeGo');
  if (pipe && go) {
    var po = new IntersectionObserver(function (es) {
      if (!es[0].isIntersecting) return; po.disconnect();
      setTimeout(function () { go.click(); }, 500);
    }, { threshold: .55 });
    po.observe(pipe);
  }

  /* ভরসা: কোনো কারণে অবজার্ভার না চললেও ৬ সেকেন্ডে সব দেখা যাবে */
  setTimeout(function () {
    $$('.rv:not(.in)').forEach(function (el) { var r = el.getBoundingClientRect(); if (r.top < window.innerHeight * 1.2) { el.classList.add('in'); if (el._onIn) { el._onIn(); el._onIn = null; } } });
  }, 6000);
})();
