/* CustodyChain — cinematic layer (see css/cinema.css). Vanilla JS, no dependencies.
   Everything degrades to a static, readable layout under prefers-reduced-motion. */
(function () {
  var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var clamp = function (v, a, b) { return Math.max(a, Math.min(b, v)); };
  var smooth = function (a, b, v) { var t = clamp((v - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };
  var mix = function (a, b, t) { return a + (b - a) * t; };

  /* swipe / drag helper: calls step(+1 | -1) */
  function swipe(el, step) {
    var x0 = null, moved = false;
    el.addEventListener("pointerdown", function (e) { x0 = e.clientX; moved = false; el.classList.add("dragging"); });
    window.addEventListener("pointerup", function (e) {
      if (x0 === null) return;
      var dx = e.clientX - x0; x0 = null; el.classList.remove("dragging");
      if (Math.abs(dx) > 40) { moved = true; step(dx < 0 ? 1 : -1); }
    });
    el.addEventListener("click", function (e) { if (moved) { e.preventDefault(); e.stopPropagation(); moved = false; } }, true);
  }

  /* ------------------------------------------------------------------
     1. Intro story — hash-chain ribbon → custody device, driven by scroll
     ------------------------------------------------------------------ */
  function story(root) {
    var track = root.querySelector(".story-track"), ribbon = root.querySelector(".ribbon"), device = root.querySelector(".device");
    var chapters = root.querySelectorAll(".chapter"), navBtns = root.querySelectorAll("[data-goto]");
    var prog = root.querySelector(".story-progress"), num = root.querySelector(".story-progress .num"), lbl = root.querySelector(".story-progress .lbl");
    var cards = device.querySelectorAll(".dcard");
    var N = window.innerWidth < 700 ? 30 : 46, plates = [];
    var palette = ["#6E2A5C", "#A12F6E", "#C2357F", "#D24E8E", "#8A4FA0", "#4C6FA8", "#3E8FA6", "#5FB3B8"];
    var hex = "0123456789abcdef";
    for (var i = 0; i < N; i++) {
      var u = i / (N - 1), k = u * (palette.length - 1), c = palette[Math.floor(k)], c2 = palette[Math.min(palette.length - 1, Math.floor(k) + 1)];
      var p = document.createElement("div"); p.className = "plate";
      p.style.setProperty("--c", c); p.style.setProperty("--c2", c2);
      var h = ""; for (var j = 0; j < 4; j++) h += hex[(i * 7 + j * 13) % 16];
      p.innerHTML = '<i class="f"></i><i class="b"></i><b>#' + (i + 1) + "·" + h + "</b><em></em>";
      ribbon.appendChild(p); plates.push(p);
    }
    var bounds = [0, 0.25, 0.5, 0.78, 1.01], names = ["Record", "Chain", "Custody", "Verify"], cur = -1, target = 0, shown = 0, t0 = performance.now();
    function progress() {
      var r = track.getBoundingClientRect(), span = track.offsetHeight - window.innerHeight;
      return clamp(-r.top / span, 0, 1);
    }
    function frame(now) {
      target = progress();
      shown = reduced ? target : mix(shown, target, 0.12);
      var p = shown, t = reduced ? 0 : (now - t0) / 1000;
      var W = Math.min(1500, window.innerWidth * 1.15);
      var flat = smooth(0.26, 0.46, p), out = smooth(0.5, 0.6, p), inn = smooth(0.52, 0.64, p);
      var chainW = Math.min(1100, window.innerWidth * 0.9), gap = chainW / N;
      for (var i = 0; i < N; i++) {
        var u = i / (N - 1);
        var x = mix((u - 0.5) * W, (u - 0.5) * chainW, flat);
        var rx = Math.sin(u * Math.PI * 2.3 + t * 0.5 + p * 9) * 85 * (1 - flat) + (1 - flat) * p * 240;
        var y = Math.sin(u * Math.PI * 1.7 + t * 0.4 + p * 5) * 70 * (1 - flat);
        var z = Math.cos(u * Math.PI * 1.3 + p * 4) * 120 * (1 - flat);
        var ry = mix(-18, 0, flat);
        var sc = mix(1, 0.62, flat);
        plates[i].style.transform = "translate3d(" + x.toFixed(1) + "px," + y.toFixed(1) + "px," + z.toFixed(1) + "px) rotateY(" + ry + "deg) rotateX(" + rx.toFixed(1) + "deg) scale(" + sc.toFixed(3) + ")";
        plates[i].style.setProperty("--lab", (flat * (1 - out)).toFixed(2));
        plates[i].style.setProperty("--gap", Math.max(0, gap - 20 * sc) + "px");
      }
      ribbon.style.opacity = (1 - out).toFixed(3);
      ribbon.style.transform = "translateY(" + (-out * 120) + "px) scale(" + (1 - out * 0.3) + ")";
      device.style.opacity = inn.toFixed(3);
      var tilt = mix(62, 50, smooth(0.6, 0.9, p)), rz = mix(-40, -28, smooth(0.6, 0.9, p));
      device.style.transform = "translate(-50%,-50%) rotateX(" + tilt + "deg) rotateZ(" + rz + "deg) scale(" + mix(0.78, 1, inn) + ")";
      for (var c = 0; c < cards.length; c++) {
        var a = smooth(0.56 + c * 0.035, 0.66 + c * 0.035, p);
        cards[c].style.setProperty("--in", (1 - a).toFixed(3));
        cards[c].style.setProperty("--lift", (a * (14 + c * 4)).toFixed(1));
        cards[c].style.setProperty("--ver", smooth(0.8 + c * 0.02, 0.84 + c * 0.02, p).toFixed(2));
      }
      device.classList.toggle("verified", p > 0.86);
      var ch = 0; for (var b = 0; b < 4; b++) if (target >= bounds[b]) ch = b;
      if (ch !== cur) {
        cur = ch;
        chapters.forEach(function (el, n) { el.classList.toggle("on", n === ch); });
        navBtns.forEach(function (el, n) { el.classList.toggle("on", n === ch); });
        if (num) num.textContent = "0" + (ch + 1);
        if (lbl) lbl.textContent = names[ch].toUpperCase();
      }
      if (prog) prog.style.setProperty("--p", target.toFixed(3));
      requestAnimationFrame(frame);
    }
    navBtns.forEach(function (btn, n) {
      btn.addEventListener("click", function () {
        var span = track.offsetHeight - window.innerHeight;
        window.scrollTo({ top: track.offsetTop + span * (bounds[n] + 0.04), behavior: reduced ? "auto" : "smooth" });
      });
    });
    requestAnimationFrame(frame);
  }

  /* ------------------------------------------------------------------
     2. Lab bookshelf
     ------------------------------------------------------------------ */
  function shelf(root) {
    var stage = root.querySelector(".shelf"), books = Array.prototype.slice.call(root.querySelectorAll(".book"));
    var pills = root.querySelectorAll("[data-filter]"), cap = root.querySelector(".shelf-foot");
    var saved = ""; try { saved = localStorage.getItem("cc-shelf") || ""; } catch (e) {}
    var sel = books.findIndex(function (b) { return b.dataset.slug === saved; });
    if (sel < 0) sel = Math.min(3, books.length - 1);       // start mid-shelf: books on both sides
    var filter = "all";
    function visible() { return books.filter(function (b) { return filter === "all" || b.dataset.group === filter; }); }
    function layout() {
      var vis = visible(); if (!vis.length) return;
      if (vis.indexOf(books[sel]) < 0) sel = books.indexOf(vis[0]);
      var si = vis.indexOf(books[sel]), narrow = stage.clientWidth < 700;
      var T = narrow ? 40 : 54, Wc = narrow ? 180 : 230, gapC = narrow ? 30 : 60;
      books.forEach(function (b) { b.classList.toggle("dim", vis.indexOf(b) < 0); b.classList.remove("sel"); b.tabIndex = -1; });
      vis.forEach(function (b, i) {
        var d = i - si, x, rot = 0, z = 0, lean = 0, y = 0;
        if (d === 0) { x = 0; rot = -90; z = 120; y = -18; }
        else {
          var side = d < 0 ? -1 : 1, k = Math.abs(d);
          x = side * (Wc / 2 + gapC + (k - 1) * (T + 6) + T / 2);
          lean = (k === 1 ? 0 : 0) + (b.dataset.lean ? +b.dataset.lean * side : 0);
          rot = side * -6;
        }
        b.style.transform = "translateX(calc(-50% + " + x + "px)) translateY(" + y + "px) translateZ(" + z + "px) rotateY(" + rot + "deg) rotateZ(" + lean + "deg)";
        b.style.zIndex = 100 - Math.abs(d);
      });
      var cur = books[sel]; cur.classList.add("sel"); cur.tabIndex = 0;
      if (cap) {
        cap.querySelector(".badge-no").textContent = cur.dataset.no;
        cap.querySelector(".cap-k").textContent = (cur.dataset.kind || "Module") + " " + cur.dataset.no + " · " + cur.dataset.unit;
        cap.querySelector(".cap-t").textContent = cur.dataset.title;
        cap.querySelector(".cap-p").textContent = cur.dataset.text;
        var a = cap.querySelector(".open"); a.href = cur.dataset.href;
        a.querySelector("b").textContent = cur.dataset.unit;
      }
      try { localStorage.setItem("cc-shelf", cur.dataset.slug); } catch (e) {}
    }
    function step(dir) {
      var vis = visible(), i = vis.indexOf(books[sel]);
      sel = books.indexOf(vis[clamp(i + dir, 0, vis.length - 1)]); layout();
    }
    books.forEach(function (b, i) {
      b.addEventListener("click", function () { if (i === sel) location.href = b.dataset.href; else { sel = i; layout(); } });
    });
    pills.forEach(function (p) {
      p.addEventListener("click", function () {
        filter = p.dataset.filter; pills.forEach(function (x) { x.classList.toggle("on", x === p); x.setAttribute("aria-pressed", x === p); }); layout();
      });
    });
    root.querySelectorAll("[data-step]").forEach(function (b) { b.addEventListener("click", function () { step(+b.dataset.step); }); });
    root.addEventListener("keydown", function (e) {
      if (e.key === "ArrowRight") { step(1); e.preventDefault(); books[sel].focus(); }
      if (e.key === "ArrowLeft") { step(-1); e.preventDefault(); books[sel].focus(); }
      if (e.key === "Enter" && e.target.classList.contains("book")) location.href = books[sel].dataset.href;
    });
    swipe(stage, step);
    window.addEventListener("resize", layout);
    layout();
  }

  /* ------------------------------------------------------------------
     3. Vault spotlight carousel
     ------------------------------------------------------------------ */
  function spotlight(root) {
    if (root.dataset.ready) return; root.dataset.ready = "1";
    var stage = root.querySelector(".spot-stage"), cards = Array.prototype.slice.call(root.querySelectorAll(".scard"));
    var dots = root.querySelector(".spot-dots"), info = root.querySelector(".spot-info"), sel = Math.min(2, cards.length - 1);
    if (!cards.length) return;
    cards.forEach(function (_, i) {
      var b = document.createElement("button"); b.type = "button"; b.setAttribute("aria-label", "Item " + (i + 1));
      b.addEventListener("click", function () { sel = i; layout(); }); dots.appendChild(b);
    });
    function layout() {
      var w = stage.clientWidth < 700 ? 150 : 236;
      cards.forEach(function (c, i) {
        var d = i - sel, a = Math.abs(d);
        var x = d * w * 1.02, z = Math.min(a, 3) * 26 - Math.max(0, a - 3) * 120, ry = clamp(-d * 15, -48, 48), y = 0;
        c.style.transform = "translate3d(" + x + "px," + y + "px," + z + "px) rotateY(" + ry + "deg)";
        c.style.opacity = a > 5 ? 0 : 1; c.style.zIndex = 50 - a;
        c.classList.toggle("center", d === 0); c.tabIndex = d === 0 ? 0 : -1;
        c.setAttribute("aria-hidden", d === 0 ? "false" : "true");
      });
      dots.querySelectorAll("button").forEach(function (b, i) { b.classList.toggle("on", i === sel); });
      var c = cards[sel];
      info.querySelector(".count").innerHTML = String(sel + 1).padStart(2, "0") + " <small>/ " + String(cards.length).padStart(2, "0") + "</small>";
      info.querySelector("h3").textContent = c.dataset.title;
      info.querySelector(".meta").innerHTML = c.querySelector("template").innerHTML;
    }
    function step(d) { sel = clamp(sel + d, 0, cards.length - 1); layout(); }
    cards.forEach(function (c, i) { c.addEventListener("click", function (e) { if (i !== sel) { e.preventDefault(); sel = i; layout(); } }); });
    root.querySelectorAll("[data-step]").forEach(function (b) { b.addEventListener("click", function () { step(+b.dataset.step); }); });
    root.addEventListener("keydown", function (e) {
      if (e.key === "ArrowRight") { step(1); e.preventDefault(); cards[sel].focus(); }
      if (e.key === "ArrowLeft") { step(-1); e.preventDefault(); cards[sel].focus(); }
    });
    swipe(stage, step);
    window.addEventListener("resize", layout);
    layout();
  }

  /* ------------------------------------------------------------------
     4. Sticky card stack — cards behind recede as the next one arrives
     ------------------------------------------------------------------ */
  function cardstack(root) {
    var items = Array.prototype.slice.call(root.children);
    if (reduced) return;
    function onScroll() {
      items.forEach(function (li, i) {
        var next = items[i + 1]; if (!next) return;
        var a = li.getBoundingClientRect(), b = next.getBoundingClientRect();
        var cover = clamp(1 - (b.top - a.top) / a.height, 0, 1);
        li.style.setProperty("--s", (1 - cover * 0.06).toFixed(4));
        li.style.setProperty("--b", (1 - cover * 0.35).toFixed(3));
      });
    }
    window.addEventListener("scroll", onScroll, { passive: true }); onScroll();
  }

  function init(scope) {
    scope = scope || document;
    scope.querySelectorAll("[data-story]").forEach(story);
    scope.querySelectorAll("[data-shelf]").forEach(shelf);
    scope.querySelectorAll("[data-spot]").forEach(spotlight);
    scope.querySelectorAll("[data-cardstack]").forEach(cardstack);
  }
  document.addEventListener("DOMContentLoaded", function () { init(); });
  document.addEventListener("htmx:afterSwap", function (e) { init(e.target); });
})();
