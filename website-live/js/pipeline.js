/* চার ধাপের পাইপলাইন: বোতামে চাপলে ধাপগুলো পরপর জ্বলে ওঠে (ব্যবহারকারীর কাজের উত্তরে অ্যানিমেশন)। */
(function () {
  var pipe = document.getElementById('pipe');
  var btn = document.getElementById('pipeGo');
  if (!pipe || !btn) return;
  var steps = Array.prototype.slice.call(pipe.querySelectorAll('.pstep'));
  var timers = [];
  function clear() { timers.forEach(clearTimeout); timers = []; steps.forEach(function (s) { s.classList.remove('is-on'); }); }
  btn.addEventListener('click', function () {
    clear();
    steps.forEach(function (s, i) { timers.push(setTimeout(function () { s.classList.add('is-on'); }, 150 + i * 750)); });
    timers.push(setTimeout(function () { /* শেষ অবস্থা কিছুক্ষণ থাকে */ }, 0));
    timers.push(setTimeout(clear, 150 + steps.length * 750 + 2500));
  });
})();
