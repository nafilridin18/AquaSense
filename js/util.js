/* সাধারণ সহায়ক ফাংশন: বাংলা সংখ্যা, সময়, ছোট ইভেন্ট-বাস। */
(function () {
  var BN = '০১২৩৪৫৬৭৮৯';
  function bn(s) { return String(s).replace(/[0-9]/g, function (d) { return BN[d]; }); }

  var nf = {};
  function num(n, digits) {
    digits = digits || 0;
    if (n === null || n === undefined || isNaN(n)) return '–';
    try {
      if (!nf[digits]) nf[digits] = new Intl.NumberFormat('bn-BD', { maximumFractionDigits: digits });
      var out = nf[digits].format(n);
      return /[0-9]/.test(out) ? bn(out) : out;
    } catch (e) {
      return bn(Number(n).toLocaleString('en-US', { maximumFractionDigits: digits }));
    }
  }

  function ago(sec) {
    sec = Math.max(0, Math.round(sec));
    if (sec < 5) return 'এইমাত্র';
    if (sec < 60) return num(sec) + ' সেকেন্ড আগে';
    if (sec < 3600) return num(Math.floor(sec / 60)) + ' মিনিট আগে';
    if (sec < 86400) return num(Math.floor(sec / 3600)) + ' ঘণ্টা আগে';
    return num(Math.floor(sec / 86400)) + ' দিন আগে';
  }

  function dur(sec) {
    sec = Math.round(sec);
    if (sec < 60) return num(sec) + ' সেকেন্ড';
    if (sec < 3600) return num(Math.round(sec / 60)) + ' মিনিট';
    var h = sec / 3600;
    return num(Math.round(h * 10) / 10, 1) + ' ঘণ্টা';
  }

  var listeners = {};
  function on(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); }
  function emit(ev, data) { (listeners[ev] || []).forEach(function (fn) { try { fn(data); } catch (e) { console.error(e); } }); }

  var mq = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : { matches: false };
  function svgEl(tag, attrs) {
    var e = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (var k in attrs) if (attrs.hasOwnProperty(k)) e.setAttribute(k, attrs[k]);
    return e;
  }

  window.AQ = { bn: bn, num: num, ago: ago, dur: dur, on: on, emit: emit, svgEl: svgEl, reduced: function () { return mq.matches; } };
})();
