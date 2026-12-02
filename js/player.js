/* হিরোর অ্যানিমেটেড গল্প-প্লেয়ার: ৬টি দৃশ্য, মোট প্রায় ৩০ সেকেন্ড, লুপে চলে।
   ভিডিও ফাইল নেই; সব ছবি SVG + CSS। প্লে/পজ, রিপ্লে, দৃশ্য-ডট (প্রগ্রেসসহ), আগে/পরে বোতাম। */
(function () {
  var root = document.getElementById('player');
  if (!root) return;
  var svg = root.querySelector('.stage-svg');
  var endcard = document.getElementById('endcard');
  var endBtn = document.getElementById('endBtn');
  var capTitle = document.getElementById('capTitle');
  var capText = document.getElementById('capText');
  var capNote = document.getElementById('capNote');
  var dotsBox = document.getElementById('dots');
  var btnPlay = document.getElementById('btnPlay');
  var btnPlayTxt = document.getElementById('btnPlayTxt');
  var rmNote = document.getElementById('rmNote');

  var SCENES = [
    { id: 's1', dur: 5000, short: 'সমস্যা', title: 'সমস্যা: আন্দাজে সেচ',
      text: 'দরকারের বেশি পানি মানেই অপচয়।',
      note: 'আন্দাজে সেচ দিলে প্লট ছাপিয়ে পানি নালায় চলে যায়।' },
    { id: 's2', dur: 5000, short: 'ঝুঁকি', title: 'ঝুঁকি: নামছে ভূগর্ভের পানি',
      text: 'বরেন্দ্র অঞ্চলে ভূগর্ভস্থ পানির স্তর ১৯৭০-এর দশকের প্রায় ৩০ ফুট থেকে নেমে এখন কোথাও ১৩০ ফুট পর্যন্ত যায়।',
      note: 'সেচ মৌসুম শেষে মাপা। সূত্র: BMDA-র প্রকৌশলীর বক্তব্য, The Daily Star।' },
    { id: 's3', dur: 6000, short: 'সমাধান', title: 'সমাধান: সেন্সর থেকে AI',
      text: 'মাটি নিজেই জানায় তার কতটুকু পানি দরকার।',
      note: 'সেন্সরের মান ESP32 হয়ে WiFi দিয়ে সার্ভার ও AI-তে যায়।' },
    { id: 's4', dur: 6000, short: 'AI', title: 'AI ভবিষ্যৎ দেখে',
      text: 'AI সামনের আর্দ্রতা আগেই আন্দাজ করে, কখন ৩০%-এর নিচে নামবে তাও বলে।',
      note: 'ছবির সংখ্যা উদাহরণ। আসল পূর্বাভাস লাইভ ড্যাশবোর্ডে দেখুন।' },
    { id: 's5', dur: 5000, short: 'ঠিক সময়ে', title: 'ঠিক সময়ে, ঠিক পরিমাণে',
      text: 'প্রয়োজন শেষ, অপচয় নেই।',
      note: 'পাম্প অল্প সময় চলে। আর্দ্রতা সবুজ ব্যান্ডে উঠলে পাম্প নিজে থেমে যায়।' },
    { id: 's6', dur: 3000, short: 'ড্যাশবোর্ড', title: 'এবার নিজে দেখুন',
      text: 'সেন্সর এখন কী জানাচ্ছে, লাইভ ড্যাশবোর্ডে দেখুন।',
      note: '' }
  ];
  var N = SCENES.length;
  var idx = -1, elapsed = 0, playing = !AQ.reduced(), visible = true, last = 0, leaveTimer = null;

  // দৃশ্য-ডট বানানো
  var dots = SCENES.map(function (sc, i) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'dot';
    b.setAttribute('aria-label', 'দৃশ্য ' + AQ.bn(i + 1) + ': ' + sc.short);
    b.title = sc.short;
    b.addEventListener('click', function () { go(i, true); });
    dotsBox.appendChild(b);
    return b;
  });

  function restart(el, cls) {
    el.classList.remove(cls);
    void el.getBoundingClientRect();
    el.classList.add(cls);
  }

  function setStatic(on) { root.classList.toggle('is-static', on); }

  function go(i, byUser) {
    i = (i + N) % N;
    var prev = idx;
    if (prev >= 0 && prev !== i) {
      var pe = svg.querySelector('#' + SCENES[prev].id);
      pe.classList.remove('is-on');
      pe.classList.add('is-leaving');
      (function (el) { setTimeout(function () { if (el.id !== SCENES[idx].id) el.classList.remove('is-leaving'); }, 700); })(pe);
    }
    idx = i; elapsed = 0;
    var el = svg.querySelector('#' + SCENES[i].id);
    el.classList.remove('is-leaving');
    restart(el, 'is-on');
    svg.classList.remove('play-fc');
    void svg.getBoundingClientRect();
    if (i === 3) svg.classList.add('play-fc');

    capTitle.textContent = SCENES[i].title;
    capText.textContent = SCENES[i].text;
    capNote.textContent = SCENES[i].note;
    var last6 = i === N - 1;
    endcard.classList.toggle('show', last6);
    endcard.setAttribute('aria-hidden', last6 ? 'false' : 'true');
    endBtn.tabIndex = last6 ? 0 : -1;

    dots.forEach(function (d, k) {
      if (k === i) d.setAttribute('aria-current', 'true'); else d.removeAttribute('aria-current');
      d.classList.toggle('is-done', k < i);
      d.style.setProperty('--p', '0%');
    });
    // বিরতিতে থেকে হাতে দৃশ্য বদলালে অ্যানিমেশন না চালিয়ে শেষ অবস্থা দেখানো হয়
    if (byUser && !playing) setStatic(true);
  }

  function setPlaying(p) {
    playing = p;
    root.classList.toggle('is-paused', !p);
    btnPlay.setAttribute('aria-label', p ? 'থামান' : 'চালান');
    btnPlayTxt.textContent = p ? 'থামান' : 'চালান';
    if (p && root.classList.contains('is-static')) {
      setStatic(false);
      go(idx, false);   // বর্তমান দৃশ্য শুরু থেকে আবার
    }
  }

  btnPlay.addEventListener('click', function () { setPlaying(!playing); });
  document.getElementById('btnReplay').addEventListener('click', function () { setStatic(false); setPlaying(true); go(0, false); });
  document.getElementById('btnPrev').addEventListener('click', function () { go(idx - 1, true); });
  document.getElementById('btnNext').addEventListener('click', function () { go(idx + 1, true); });

  // যখন দেখা যাচ্ছে না, টাইমার থামে (ব্যবহারকারীর পছন্দ বদলায় না)
  if ('IntersectionObserver' in window) {
    new IntersectionObserver(function (es) { visible = es[0].isIntersecting; }, { threshold: 0.25 }).observe(root);
  }

  function frame(ts) {
    if (last && playing && visible && !document.hidden) {
      elapsed += Math.min(ts - last, 100);
      var sc = SCENES[idx];
      var p = Math.min(1, elapsed / sc.dur);
      dots[idx].style.setProperty('--p', (p * 100).toFixed(1) + '%');
      if (elapsed >= sc.dur) go(idx + 1, false);
    }
    last = ts;
    requestAnimationFrame(frame);
  }

  // শুরু
  root.classList.toggle('is-paused', !playing);
  if (AQ.reduced()) { rmNote.hidden = false; btnPlay.setAttribute('aria-label', 'চালান'); btnPlayTxt.textContent = 'চালান'; setStatic(true); }
  go(0, false);
  requestAnimationFrame(frame);
})();
