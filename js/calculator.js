/* পানি বাঁচানোর হিসাব। কোনো নির্দিষ্ট সঞ্চয়ের % দাবি করা হয় না; হার ব্যবহারকারী নিজে বাছেন (ডিফল্ট ২০%, উদাহরণ)। */
(function () {
  var f = document.getElementById('calcForm');
  if (!f) return;
  var $ = function (id) { return document.getElementById(id); };
  var area = $('cArea'), unit = $('cUnit'), bigha = $('cBigha'), per = $('cPer'), count = $('cCount'), rate = $('cRate');
  var rateOut = $('cRateOut'), bighaRow = $('bighaRow');

  function val(el) { var v = parseFloat(el.value); return isFinite(v) && v >= 0 ? v : null; }

  function calc() {
    rateOut.textContent = AQ.num(rate.value) + '%';
    bighaRow.hidden = unit.value !== 'bigha';
    var a = val(area), p = val(per), c = val(count), b = val(bigha);
    var sot = a === null ? null : (unit.value === 'bigha' ? (b === null || b <= 0 ? null : a * b) : a);
    var ok = sot !== null && p !== null && c !== null && sot > 0 && p > 0 && c > 0;
    $('calcEmpty').hidden = ok;
    $('calcRes').hidden = !ok;
    if (!ok) return;
    var r = parseFloat(rate.value) / 100;
    var perIrr = sot * p;           // এক সেচে মোট লিটার
    var total = perIrr * c;         // মৌসুমে মোট লিটার
    var save = total * r;
    var saveR = Math.round(save);
    if (AQ.tween) AQ.tween($('rSaveL'), saveR, 0, 700); else $('rSaveL').textContent = AQ.num(saveR);
    $('rTotal').textContent = AQ.num(Math.round(total));
    $('rRate').textContent = AQ.num(rate.value) + '%';
    $('rSaveN').textContent = AQ.num(Math.round(c * r * 10) / 10, 1);
  }
  ['input', 'change'].forEach(function (ev) { f.addEventListener(ev, calc); });
  f.addEventListener('submit', function (e) { e.preventDefault(); });
  calc();
})();
