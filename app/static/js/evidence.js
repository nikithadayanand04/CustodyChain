/* Evidence dossier: verify, acknowledge, custody journey, transport replay, hand-over. */
(function () {
  window.verifyItem = function (id) {
    return {
      busy: false, report: null, state: "",
      run: function () {
        var self = this; this.busy = true; this.state = "scanning";
        CC.json("/api/evidence/" + id + "/verify", { method: "POST" }).then(function (r) {
          self.busy = false;
          if (!r.steps) { self.state = ""; CC.toast(r.error || "Verification could not run.", "danger"); return; }
          self.report = r; self.state = r.ok ? "ok" : "bad";
          CC.toast(r.ok ? "All checks passed — recorded as check #" + r.check_id + "." : "Verification FAILED — recorded for the auditor.", r.ok ? "success" : "danger");
        });
      }
    };
  };

  window.ackForm = function (custodyId) {
    return {
      intact: true, note: "", busy: false,
      send: function () {
        var self = this; this.busy = true;
        CC.json("/api/custody/" + custodyId + "/ack", { method: "POST", body: { seal_intact: this.intact ? "1" : "0", note: this.note } }).then(function (r) {
          self.busy = false;
          if (!r.ok) { CC.toast(r.error, "danger"); return; }
          CC.toast("Receipt acknowledged.", "success"); setTimeout(function () { location.reload(); }, 600);
        });
      }
    };
  };

  /* custody journey — an SVG drawn from /api/chain/<id> */
  window.journey = function (id) {
    return {
      rows: [], sel: null,
      load: function () {
        var self = this;
        CC.json("/api/chain/" + id).then(function (d) { if (d.chain) { self.rows = d.chain; self.draw(); } });
      },
      draw: function () {
        var self = this, n = this.rows.length, gapX = 150, W = Math.max(40 + (n - 1) * gapX + 80, 320), H = 150;
        var svg = '<svg viewBox="0 0 ' + W + " " + H + '" width="' + W + '" height="' + H + '">';
        this.rows.forEach(function (r, i) {
          var x = 50 + i * gapX, y = 62;
          if (i > 0) {
            var bad = r.gap_status && ["GAP", "OVERLAP", "BROKEN_LINK"].indexOf(r.gap_status) >= 0, len = gapX - 44;
            svg += '<path class="edge ' + (bad ? "gap" : "drawn") + '" style="--len:' + len + ";--d:" + (i * 0.22) + 's" d="M' + (x - gapX + 22) + " " + y + " H" + (x - 22) + '"/>';
            svg += '<text x="' + (x - gapX / 2) + '" y="' + (y - 10) + '" text-anchor="middle" class="lane-label" style="font-size:9px">' + CC.esc(r.purpose.toLowerCase()) + "</text>";
          }
          var cur = !r.released_at;
          svg += '<g class="jnode' + (cur ? " current" : "") + '" data-i="' + i + '" tabindex="0" role="button" aria-label="' + CC.esc(r.holder) + '">' +
            '<circle class="ring" cx="' + x + '" cy="' + y + '" r="21"/><text x="' + x + '" y="' + (y + 4) + '" text-anchor="middle">' + CC.esc(CC.initials(r.holder)) + "</text>" +
            (i > 0 ? '<circle class="' + (r.acknowledged_at ? (r.seal_intact === 0 ? "bad" : "ack") : "noack") + '" cx="' + (x + 15) + '" cy="' + (y - 15) + '" r="4.5" style="' + (r.seal_intact === 0 ? "fill:var(--red)" : "") + '"/>' : "") +
            '<text class="jlabel" x="' + x + '" y="' + (y + 40) + '" text-anchor="middle">HOP ' + r.hop + (cur ? " · NOW" : "") + "</text>" +
            '<text class="jsub" x="' + x + '" y="' + (y + 54) + '" text-anchor="middle">' + CC.esc((r.holder || "").split(" ").slice(-1)[0]) + " · " + CC.esc(r.role) + "</text></g>";
        });
        svg += "</svg>";
        var st = this.$refs.stage; st.innerHTML = svg;
        st.querySelectorAll(".jnode").forEach(function (g) {
          var open = function () { self.sel = self.rows[+g.dataset.i]; };
          g.addEventListener("click", open);
          g.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } });
        });
        st.scrollLeft = st.scrollWidth;
      }
    };
  };

  /* transport replay over Leaflet (OSM tiles, darkened in CSS) */
  window.transportMap = function (url) {
    return {
      legs: [], loaded: false, pos: 100, time: "—", legend: "", map: null, pts: [], marker: null, timer: null,
      init: function () {
        var self = this;
        CC.json(url).then(function (d) {
          self.loaded = true; self.legs = (d.legs || []).filter(function (l) { return l.points.length; });
          if (!self.legs.length || !window.L) return;
          self.$nextTick(function () { self.render(); });
        });
      },
      render: function () {
        if (this.map || this.$refs.map._leaflet_id) return;   // init can fire twice (x-init + Alpine's auto-init)
        var self = this, m = L.map(this.$refs.map, { scrollWheelZoom: false }), all = [];
        L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 18, attribution: "© OpenStreetMap", referrerPolicy: "strict-origin-when-cross-origin" }).addTo(m);
        var broken = 0;
        this.legs.forEach(function (leg) {
          var ll = leg.points.map(function (p) { return [p.lat, p.lng]; });
          L.polyline(ll, { color: leg.seal_broken ? "#D2423A" : "#7B3A8E", weight: 4, opacity: .9 }).addTo(m);
          leg.points.forEach(function (p) { all.push(p); if (!p.seal) { broken++; L.marker([p.lat, p.lng], { icon: L.divIcon({ className: "", html: '<div class="seal-pulse"></div>' }) }).addTo(m); } });
        });
        all.sort(function (a, b) { return a.t < b.t ? -1 : 1; });
        this.pts = all; m.fitBounds(all.map(function (p) { return [p.lat, p.lng]; }), { padding: [24, 24] });
        this.marker = L.circleMarker([all[all.length - 1].lat, all[all.length - 1].lng], { radius: 7, color: "#fff", fillColor: "#2F5BEA", fillOpacity: 1 }).addTo(m);
        this.map = m;
        this.legend = this.legs.length + " transport leg(s) · " + all.length + " GPS pings" + (broken ? " · " + broken + " ping(s) reported a BROKEN seal" : " · seal intact throughout");
        this.scrub();
      },
      scrub: function () {
        if (!this.pts.length) return;
        var p = this.pts[Math.min(Math.round(this.pos / 100 * (this.pts.length - 1)), this.pts.length - 1)];
        this.marker.setLatLng([p.lat, p.lng]); this.time = CC.fmtTime(p.t) + (p.seal ? "" : " · seal broken");
      },
      play: function () {
        var self = this; clearInterval(this.timer); this.pos = 0;
        this.timer = setInterval(function () { self.pos = Math.min(self.pos + 1, 100); self.scrub(); if (self.pos >= 100) clearInterval(self.timer); }, 60);
      }
    };
  };

  window.transfer = function (id) {
    return {
      purpose: "STORAGE", to: "", unit: "", toName: "", toInitials: "", confirming: false, busy: false, error: "", done: "",
      pick: function (e) {
        var o = e.target.selectedOptions[0];
        this.toName = o && o.value ? o.dataset.name : ""; this.toInitials = this.toName ? CC.initials(this.toName) : "";
        if (o && o.dataset.unit) this.unit = o.dataset.unit;
        this.confirming = false; this.error = "";
      },
      submit: function () {
        var self = this; this.busy = true; this.error = "";
        CC.json("/api/transfer", { method: "POST", body: { evidence_id: id, to_officer_id: this.to, to_unit_id: this.unit, purpose: this.purpose } }).then(function (r) {
          self.busy = false;
          if (!r.ok) { self.error = r.error; self.confirming = false; return; }
          self.done = "Handed over to " + self.toName + " (custody #" + r.custody_id + "). They will be asked to acknowledge receipt.";
        });
      }
    };
  };
})();
