/* CustodyChain — shared front-end (shell, palette, notifications, toasts, confirm, helpers).
   Page-specific behaviour lives in evidence.js, wizard.js, custody.js and lab.js. */
(function () {
  "use strict";
  var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var csrf = function () { var m = document.querySelector('meta[name="csrf-token"]'); return m ? m.content : ""; };
  var CC = window.CC = { reduced: reduced, csrf: csrf };

  /* ---------- helpers ---------- */
  CC.toast = function (msg, kind) {
    var stack = document.getElementById("toasts");
    if (!stack) return;
    var el = document.createElement("div");
    el.className = "toast-cc " + (kind || "");
    el.setAttribute("role", "status");
    el.innerHTML = "<span></span><button type='button' aria-label='Dismiss'>×</button>";
    el.querySelector("span").textContent = msg;
    el.querySelector("button").onclick = function () { el.remove(); };
    stack.appendChild(el);
    setTimeout(function () { fade(el); }, 6500);
  };
  function fade(el) {
    if (!el.isConnected) return;
    if (reduced || !el.animate) { el.remove(); return; }
    el.animate([{ opacity: 1 }, { opacity: 0, transform: "translateY(6px)" }], { duration: 240 }).onfinish = function () { el.remove(); };
  }
  CC.json = function (url, opts) {
    opts = opts || {};
    opts.credentials = "same-origin";
    opts.headers = Object.assign({ "X-CSRFToken": csrf(), "Accept": "application/json" }, opts.headers || {});
    if (opts.body && typeof opts.body !== "string" && !(opts.body instanceof FormData)) {
      opts.body = JSON.stringify(opts.body);
      opts.headers["Content-Type"] = "application/json";
    }
    return fetch(url, opts).then(function (r) {
      return r.json().catch(function () { return { ok: false, error: "Unexpected server response (" + r.status + ")." }; })
        .then(function (j) { if (j && typeof j === "object" && !Array.isArray(j)) j._status = r.status; return j; });
    }).catch(function () { return { ok: false, error: "Could not reach the server. Check the connection and try again." }; });
  };
  CC.upload = function (url, form, onProgress) {
    return new Promise(function (resolve) {
      var x = new XMLHttpRequest();
      x.open("POST", url);
      x.setRequestHeader("X-CSRFToken", csrf());
      x.setRequestHeader("Accept", "application/json");
      x.upload.onprogress = function (e) { if (e.lengthComputable && onProgress) onProgress(Math.round(e.loaded / e.total * 100)); };
      x.onload = function () {
        var j; try { j = JSON.parse(x.responseText); } catch (e) {
          j = { ok: false, error: x.status === 413 ? "The file is larger than the 2 GB limit." : "Upload failed (" + x.status + ")." }; }
        resolve(j);
      };
      x.onerror = function () { resolve({ ok: false, error: "The upload was interrupted. Check the connection and retry." }); };
      x.send(form);
    });
  };
  CC.fmtSize = function (n) {
    var u = ["B", "KB", "MB", "GB"], i = 0;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return (i ? n.toFixed(1) : n) + " " + u[i];
  };
  CC.evid = function (id) { return "EV-" + String(id).padStart(4, "0"); };
  CC.fmtTime = function (iso) {
    if (!iso) return "—";
    var d = new Date(iso.replace(" ", "T"));
    if (isNaN(d)) return iso;
    return d.toLocaleString([], { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
  };
  CC.initials = function (name) {
    var p = (name || "?").replace(/\./g, " ").split(/\s+/).filter(Boolean);
    return ((p.length > 1 ? p[p.length - 2][0] : "") + p[p.length - 1][0]).toUpperCase();
  };
  CC.esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); };

  /* SHA-256 of a File, chunked (works for multi-GB files without loading them whole) */
  CC.sha256File = function (file, onProgress) {
    if (window.hashwasm && hashwasm.createSHA256) {
      return hashwasm.createSHA256().then(function (h) {
        h.init();
        var size = 8 * 1024 * 1024, off = 0;
        function next() {
          if (off >= file.size) return Promise.resolve(h.digest("hex"));
          return file.slice(off, off + size).arrayBuffer().then(function (buf) {
            h.update(new Uint8Array(buf)); off += size;
            if (onProgress) onProgress(Math.min(100, Math.round(off / file.size * 100)));
            return next();
          });
        }
        return next();
      });
    }
    if (!window.crypto || !crypto.subtle) return Promise.reject(new Error("Browser hashing needs https or localhost."));
    return file.arrayBuffer().then(function (b) { return crypto.subtle.digest("SHA-256", b); })
      .then(function (h) { return Array.from(new Uint8Array(h)).map(function (b) { return b.toString(16).padStart(2, "0"); }).join(""); });
  };

  /* ---------- confirmation dialog ---------- */
  CC.confirm = function (text, okLabel) {
    return new Promise(function (resolve) {
      var w = document.createElement("div");
      w.className = "modal fade"; w.tabIndex = -1; w.setAttribute("role", "dialog"); w.setAttribute("aria-modal", "true");
      w.innerHTML = '<div class="modal-dialog modal-dialog-centered"><div class="modal-content"><div class="modal-body p-4">' +
        '<p class="eyebrow mb-3">Please confirm</p><p class="serif" style="font-size:1.35rem;line-height:1.3"></p></div>' +
        '<div class="modal-footer"><button type="button" class="btn btn-ghost" data-no>Cancel</button>' +
        '<button type="button" class="btn btn-primary" data-yes></button></div></div></div>';
      w.querySelector("p.serif").textContent = text;
      w.querySelector("[data-yes]").textContent = okLabel || "Confirm";
      document.body.appendChild(w);
      var m = new bootstrap.Modal(w), yes = false;
      w.querySelector("[data-yes]").onclick = function () { yes = true; m.hide(); };
      w.querySelector("[data-no]").onclick = function () { m.hide(); };
      w.addEventListener("hidden.bs.modal", function () { w.remove(); resolve(yes); });
      w.addEventListener("shown.bs.modal", function () { w.querySelector("[data-yes]").focus(); });
      m.show();
    });
  };

  /* ---------- theme ---------- */
  function setTheme(t) {
    document.documentElement.dataset.theme = t; document.documentElement.dataset.bsTheme = t;
    try { localStorage.setItem("cc-theme", t); } catch (e) { /* private mode: not remembered */ }
    document.dispatchEvent(new CustomEvent("cc-theme"));
  }

  /* ---------- Alpine components shared by every page ---------- */
  window.palette = function () {
    return {
      isOpen: false, q: "", items: [], sel: 0,
      init: function () { var self = this; document.addEventListener("click", function (e) { if (e.target.closest("[data-palette-open]")) self.open(); }); },
      globalKey: function (e) {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); this.isOpen ? this.close() : this.open(); }
        if (e.key === "Escape" && this.isOpen) this.close();
      },
      open: function () { this.isOpen = true; this.q = ""; this.fetchItems(); this.$nextTick(function () { this.$refs.q && this.$refs.q.focus(); }.bind(this)); },
      close: function () { this.isOpen = false; },
      fetchItems: function () {
        var self = this;
        fetch("/api/palette?q=" + encodeURIComponent(this.q), { credentials: "same-origin" }).then(function (r) { return r.json(); })
          .then(function (d) { self.items = d.items || []; self.sel = 0; }).catch(function () { self.items = []; });
      },
      navKey: function (e) {
        if (e.key === "ArrowDown") { e.preventDefault(); this.sel = Math.min(this.sel + 1, this.items.length - 1); }
        else if (e.key === "ArrowUp") { e.preventDefault(); this.sel = Math.max(this.sel - 1, 0); }
        else if (e.key === "Enter" && this.items[this.sel]) location.href = this.items[this.sel].url;
      }
    };
  };
  window.notes = function () {
    return {
      open: false, items: [], count: 0,
      init: function () { this.load(); },
      load: function () {
        var self = this;
        fetch("/api/notifications", { credentials: "same-origin" }).then(function (r) { return r.json(); })
          .then(function (d) { self.items = d.items || []; self.count = d.count || 0; }).catch(function () {});
      },
      toggle: function () { this.open = !this.open; if (this.open) this.load(); }
    };
  };

  /* ---------- boot ---------- */
  /* JS twin of ui.glyph_svg — same hash, same picture */
  CC.glyph = function (h, size, cls) {
    if (!h || h.length !== 64) return "";
    size = size || 96; var c = size / 2, b = [], paths = "";
    for (var i = 0; i < 64; i += 2) b.push(parseInt(h.substr(i, 2), 16));
    var hue = Math.floor(parseInt(h.substr(0, 3), 16) * 360 / 4096);
    for (var ring = 0; ring < 8; ring++) {
      var r = size * (0.12 + ring * 0.047);
      for (var seg = 0; seg < 4; seg++) {
        var k = (ring * 4 + seg) % 32, start = (b[k] / 255) * 360 + seg * 90, sweep = 25 + (b[(k + 7) % 32] / 255) * 55;
        var a0 = start * Math.PI / 180, a1 = (start + sweep) * Math.PI / 180;
        paths += '<path d="M' + (c + r * Math.cos(a0)).toFixed(1) + " " + (c + r * Math.sin(a0)).toFixed(1) + "A" + r.toFixed(1) + " " + r.toFixed(1) +
          " 0 0 1 " + (c + r * Math.cos(a1)).toFixed(1) + " " + (c + r * Math.sin(a1)).toFixed(1) + '" style="--i:' + (ring * 4 + seg) + '"/>';
      }
    }
    return '<svg class="' + (cls || "glyph draw") + '" viewBox="0 0 ' + size + " " + size + '" width="' + size + '" height="' + size +
      '" role="img" aria-label="Fingerprint of hash ' + h.substr(0, 8) + '"><circle cx="' + c + '" cy="' + c + '" r="' + (size * 0.05).toFixed(1) +
      '" class="glyph-core"/><g style="--h:' + hue + '">' + paths + "</g></svg>";
  };
  CC.download = function (name, text) {
    var a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    a.download = name; document.body.appendChild(a); a.click(); setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 500);
  };
  CC.drawGlyphs = function (root) {
    if (reduced) return;
    (root || document).querySelectorAll("svg.glyph[data-draw]").forEach(function (g) { g.classList.add("draw"); });
  };
  CC.countUp = function (root) {
    (root || document).querySelectorAll("[data-count]").forEach(function (el) {
      var to = parseInt(el.dataset.count, 10) || 0;
      if (reduced || to === 0) { el.textContent = to; return; }
      var t0 = performance.now();
      (function step(now) { var p = Math.min((now - t0) / 900, 1); el.textContent = Math.round(to * (1 - Math.pow(1 - p, 3))); if (p < 1) requestAnimationFrame(step); })(t0);
    });
  };

  // Bootstrap modals must live at the top level, outside animated/transformed page wrappers
  document.addEventListener("show.bs.modal", function (e) {
    if (e.target.parentElement !== document.body) document.body.appendChild(e.target);
  });
  document.addEventListener("DOMContentLoaded", function () {
    document.addEventListener("click", function (e) {
      if (e.target.closest("[data-theme-toggle]")) setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
      var cp = e.target.closest("[data-copy]");
      if (cp && navigator.clipboard) navigator.clipboard.writeText(cp.dataset.copy).then(function () { CC.toast("Copied to clipboard.", "success"); });
      var dt = e.target.closest("[data-dismiss-toast]");
      if (dt) dt.closest(".toast-cc").remove();
      var row = e.target.closest("tr[data-href]");
      if (row && !e.target.closest("a, button, input, select, label")) location.href = row.dataset.href;
    });
    document.querySelectorAll("[data-autohide]").forEach(function (el) { setTimeout(function () { fade(el); }, 7000); });
    document.addEventListener("submit", function (e) {
      var f = e.target;
      if (f.dataset.confirm && !f.dataset.confirmed) {
        e.preventDefault();
        var sub = e.submitter;
        CC.confirm(f.dataset.confirm, f.dataset.confirmLabel).then(function (yes) {
          if (!yes) return;
          f.dataset.confirmed = "1";
          if (sub && sub.name) { var h = document.createElement("input"); h.type = "hidden"; h.name = sub.name; h.value = sub.value; f.appendChild(h); }
          f.querySelectorAll("button:not([type=button])").forEach(function (b) { b.setAttribute("aria-busy", "true"); });
          f.submit();
        });
      } else if (!f.hasAttribute("hx-get") && !f.hasAttribute("hx-post")) {
        var b = e.submitter || f.querySelector("button:not([type=button])");
        if (b && !f.closest("[x-data]")) b.setAttribute("aria-busy", "true");
      }
    });
    CC.drawGlyphs();
    CC.countUp();
  });
  document.addEventListener("htmx:configRequest", function (e) { e.detail.headers["X-CSRFToken"] = csrf(); });
  document.addEventListener("htmx:afterSwap", function (e) { CC.drawGlyphs(e.target); });
  document.addEventListener("htmx:responseError", function () { CC.toast("The server could not complete that request. Try again.", "danger"); });
})();
