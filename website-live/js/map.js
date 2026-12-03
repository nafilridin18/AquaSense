/* বাংলাদেশের ইন্টারঅ্যাকটিভ মানচিত্র: দুটি স্তর (মাটির ধরন / ডেমো আর্দ্রতা), তথ্য-প্যানেল, ডিভাইস-পিন।
   ডেটা: data/bd-divisions.js (geoBoundaries, CC0) ও data/soil-info.js */
(function () {
  var svg = document.getElementById('bdMap');
  if (!svg || !window.BD_MAP) return;
  var cfg = window.AQUA_CONFIG || {};
  var LOW = cfg.LOW || 30, HIGH = cfg.HIGH || 60;
  var panel = document.getElementById('mapPanel');
  var mpTitle = document.getElementById('mpTitle');
  var mpBody = document.getElementById('mpBody');
  var legend = document.getElementById('mapLegend');
  var demoTag = document.getElementById('mapDemoTag');
  var tabs = Array.prototype.slice.call(document.querySelectorAll('.mtab'));
  var SHORT = { tista: 'তিস্তা পলি', barind: 'বরেন্দ্র', brahmaputra: 'ব্রহ্মপুত্র পলি', madhupur: 'মধুপুর', ganges: 'গঙ্গা পলি', coastal: 'লবণাক্ত উপকূল', hill: 'পাহাড়ি', mixed: 'মিশ্র' };
  var BAND = [
    { max: LOW, color: '#C9915C', label: 'শুকনো (৩০%-এর নিচে)' },
    { max: HIGH, color: '#7DB04B', label: 'ঠিক আছে (৩০–৬০%)' },
    { max: 101, color: '#4C9AD6', label: 'ভেজা (৬০%-এর উপরে)' }
  ];
  var layer = 'soil', selected = null, groups = {};

  svg.setAttribute('viewBox', BD_MAP.viewBox);
  // লেবেল ডিভাইস-পিনের সাথে না মিশতে ঢাকার লেবেল একটু সরানো (SVG একক)
  var LABEL_SHIFT = { dhaka: [-34, 44] };

  function bandOf(v) { for (var i = 0; i < BAND.length; i++) if (v < BAND[i].max) return BAND[i]; return BAND[2]; }
  function soilOf(id) { var d = DIVISION_SOIL[id]; return d ? SOIL_TYPES[d.main] : null; }

  BD_MAP.divisions.forEach(function (d) {
    var sh = LABEL_SHIFT[d.id] || [0, 0];
    var g = AQ.svgEl('g', { 'class': 'dv', tabindex: '0', role: 'button', 'data-id': d.id, 'aria-pressed': 'false' });
    g.appendChild(AQ.svgEl('path', { 'class': 'shape', d: d.path }));
    var t1 = AQ.svgEl('text', { 'class': 'dn', x: d.label[0] + sh[0], y: d.label[1] + sh[1], 'text-anchor': 'middle' });
    t1.textContent = d.nameBn;
    var t2 = AQ.svgEl('text', { 'class': 'ds', x: d.label[0] + sh[0], y: d.label[1] + sh[1] + 17, 'text-anchor': 'middle' });
    g.appendChild(t1); g.appendChild(t2);
    g.addEventListener('click', function () { select(d.id); });
    g.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); select(d.id); }
    });
    svg.appendChild(g);
    groups[d.id] = { g: g, sub: t2, d: d };
  });

  // ডিভাইস পিন
  var pin = AQ.svgEl('g', { 'class': 'pin', role: 'img' });
  var pinHalo = AQ.svgEl('circle', { 'class': 'halo', r: 16 });
  var pinCore = AQ.svgEl('circle', { 'class': 'core', r: 7 });
  var pinText = AQ.svgEl('text', { x: 0, y: -16, 'text-anchor': 'middle' });
  pin.appendChild(pinHalo); pin.appendChild(pinCore); pin.appendChild(pinText);
  svg.appendChild(pin);
  function placePin() {
    var L = cfg.DEVICE_LOCATION || { lat: 23.8103, lon: 90.4125, label: 'সেন্সর ডিভাইস' };
    var p = BD_MAP.proj;
    var x = (L.lon - p.lon0) * p.k * p.scale, y = (p.lat1 - L.lat) * p.scale;
    pin.setAttribute('transform', 'translate(' + x.toFixed(1) + ' ' + y.toFixed(1) + ')');
    pin.setAttribute('aria-label', L.label || 'সেন্সর ডিভাইস');
    pinText.textContent = '';
    pin.dataset.base = L.label || 'সেন্সর ডিভাইস';
    var ti = AQ.svgEl('title', {}); ti.textContent = L.label || 'সেন্সর ডিভাইস';
    pin.insertBefore(ti, pin.firstChild);
  }
  placePin();
  var liveM = null;
  AQ.on('status', function (s) {
    liveM = (s && s.live && typeof s.moisture === 'number') ? s.moisture : null;
    pinText.textContent = liveM === null ? '' : 'আর্দ্রতা ' + AQ.num(liveM, 0) + '% (লাইভ)';
    // লেখা ডান দিকে সরে গেলে প্রান্ত কাটা না পড়ে, তাই পিনের বাঁ দিকে বসানো
    pinText.setAttribute('text-anchor', 'end'); pinText.setAttribute('x', -14); pinText.setAttribute('y', 5);
  });

  function drawLegend() {
    legend.innerHTML = '';
    var items;
    if (layer === 'soil') {
      var used = {};
      Object.keys(DIVISION_SOIL).forEach(function (k) { used[DIVISION_SOIL[k].main] = true; });
      items = Object.keys(SOIL_TYPES).filter(function (k) { return used[k]; }).map(function (k) { return { c: SOIL_TYPES[k].color, l: SOIL_TYPES[k].name }; });
    } else {
      items = BAND.map(function (b) { return { c: b.color, l: b.label }; });
    }
    items.push({ pin: true, l: 'সেন্সর ডিভাইসের অবস্থান' });
    items.forEach(function (it) {
      var li = document.createElement('li');
      var i = document.createElement('i');
      if (it.pin) { i.style.background = '#0F3D3E'; i.style.borderRadius = '50%'; } else { i.style.background = it.c; }
      li.appendChild(i); li.appendChild(document.createTextNode(it.l));
      legend.appendChild(li);
    });
  }

  function paint() {
    BD_MAP.divisions.forEach(function (d) {
      var o = groups[d.id], shape = o.g.firstChild, s = soilOf(d.id), v = DEMO_MOISTURE[d.id];
      var label;
      if (layer === 'soil') {
        shape.style.fill = s ? s.color : '#ccc';
        o.sub.textContent = SHORT[DIVISION_SOIL[d.id].main] || '';
        label = d.nameBn + ' বিভাগ, প্রধান মাটি: ' + (s ? s.name : 'অজানা') + ' (আনুমানিক)';
      } else {
        shape.style.fill = bandOf(v).color;
        o.sub.textContent = AQ.num(v) + '%';
        label = d.nameBn + ' বিভাগ, ডেমো আর্দ্রতা ' + AQ.num(v) + ' শতাংশ (ডেমো ডেটা)';
      }
      o.g.setAttribute('aria-label', label);
    });
    demoTag.hidden = layer !== 'moist';
    drawLegend();
    if (selected) renderPanel(selected, false);
  }

  function row(dt, ddHtml) { return '<dt>' + dt + '</dt><dd>' + ddHtml + '</dd>'; }
  function chip(s) { return '<span class="chip"><i style="background:' + s.color + '"></i>' + s.name + '</span>'; }

  function renderPanel(id, animate) {
    var o = groups[id], d = o.d, info = DIVISION_SOIL[id], s = SOIL_TYPES[info.main];
    mpTitle.textContent = d.nameBn + ' বিভাগ';
    var h = '<dl>';
    if (layer === 'moist') {
      var v = DEMO_MOISTURE[id], b = bandOf(v);
      var meaning = v < LOW ? 'এই মানে সেচ দরকার হতো।' : (v > HIGH ? 'এই মানে এখন সেচ দরকার নেই।' : 'এই মান সেচের ঠিক পরিসরে আছে।');
      h += row('মাটির আর্দ্রতা (ডেমো)', '<strong>' + AQ.num(v) + '%</strong> · ' + b.label.split(' (')[0] + '। ' + meaning +
        '<br><span class="mp-demo">ডেমো ডেটা, সত্যিকারের পাঠ নয়</span>');
    }
    var others = info.others.map(function (k) { return chip(SOIL_TYPES[k]); }).join(' ');
    h += row('প্রধান মাটি (আনুমানিক)', chip(s) + (others ? '<br>অন্য ধরন: ' + others : ''));
    h += row('বৈশিষ্ট্য', s.feature + ' ' + info.note);
    if (id === 'rajshahi') {
      h += row('পানির অবস্থা', 'বরেন্দ্রে ভূগর্ভস্থ পানির স্তর ১৯৭০-এর দশকের প্রায় ৩০ ফুট থেকে নেমে সেচ মৌসুম শেষে এখন কোথাও ১৩০ ফুট পর্যন্ত যায় (BMDA-র প্রকৌশলীর বক্তব্য, The Daily Star)।');
    }
    h += row('সেচের সাধারণ পরামর্শ', s.tip);
    h += '</dl><p class="hint">আনুমানিক, বিস্তারিত জানতে SRDI মাটি জরিপ দেখুন। এক বিভাগে একাধিক ধরনের মাটি থাকে।</p>';
    mpBody.innerHTML = h;
    if (animate) { mpBody.classList.remove('panel-anim'); void mpBody.offsetWidth; mpBody.classList.add('panel-anim'); }
  }

  function select(id) {
    if (selected && groups[selected]) { groups[selected].g.classList.remove('is-sel'); groups[selected].g.setAttribute('aria-pressed', 'false'); }
    selected = id;
    groups[id].g.classList.add('is-sel'); groups[id].g.setAttribute('aria-pressed', 'true');
    // নির্বাচিত বিভাগ সবার উপরে আনা, যাতে সীমানা পরিষ্কার দেখায়
    svg.insertBefore(groups[id].g, pin);
    renderPanel(id, true);
    if (window.matchMedia('(max-width: 859px)').matches) {
      panel.scrollIntoView({ behavior: AQ.reduced() ? 'auto' : 'smooth', block: 'nearest' });
    }
  }

  tabs.forEach(function (t) {
    t.addEventListener('click', function () {
      layer = t.getAttribute('data-layer');
      tabs.forEach(function (x) { var on = x === t; x.classList.toggle('is-on', on); x.setAttribute('aria-checked', on ? 'true' : 'false'); });
      paint();
    });
    t.addEventListener('keydown', function (e) {
      var i = tabs.indexOf(t), n = null;
      if (e.key === 'ArrowRight' || e.key === 'ArrowDown') n = tabs[(i + 1) % tabs.length];
      if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') n = tabs[(i - 1 + tabs.length) % tabs.length];
      if (n) { e.preventDefault(); n.focus(); n.click(); }
    });
  });

  paint();
})();
