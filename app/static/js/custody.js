/* Custody network — officers on a ring, hand-overs as curved arrows (from /api/custody/network). */
(function () {
  var ROLE_COLOR = { IO: "var(--amber)", CUSTODIAN: "var(--teal)", ANALYST: "#8FA7E8", COURT: "#C99BE0", ADMIN: "var(--muted)", AUDITOR: "var(--muted)" };
  window.custodyNet = function (selected) {
    return {
      item: selected || "", officer: "", from: "", to: "", nodes: [], edges: [], count: 0,
      init: function () { this.load(); },
      load: function () {
        var self = this, q = new URLSearchParams();
        if (this.officer) q.set("officer", this.officer); if (this.from) q.set("from", this.from); if (this.to) q.set("to", this.to);
        CC.json("/api/custody/network?" + q.toString()).then(function (d) { self.nodes = d.nodes || []; self.edges = d.edges || []; self.count = d.count || 0; self.draw(); });
      },
      listed: function () {
        var self = this, l = this.item ? this.edges.filter(function (e) { return e.evidence_id == self.item; }) : this.edges.slice(-12).reverse();
        return l;
      },
      highlight: function () { this.draw(); },
      draw: function () {
        var W = 640, H = 520, cx = W / 2, cy = H / 2 + 6, R = Math.min(W, H) / 2 - 70, n = this.nodes.length, pos = {}, self = this;
        this.nodes.forEach(function (o, i) { var a = -Math.PI / 2 + i * 2 * Math.PI / Math.max(n, 1); pos[o.officer_id] = { x: cx + R * Math.cos(a), y: cy + R * Math.sin(a), a: a }; });
        var svg = '<svg viewBox="0 0 ' + W + " " + H + '" width="100%" style="max-height:560px"><defs>' +
          '<marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="var(--line-strong)"/></marker>' +
          '<marker id="ahl" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="var(--amber)"/></marker></defs>';
        var pairs = {};
        this.edges.forEach(function (e, k) {
          var a = pos[e.from_officer_id], b = pos[e.to_officer_id]; if (!a || !b) return;
          var key = e.from_officer_id + "-" + e.to_officer_id; pairs[key] = (pairs[key] || 0) + 1;
          var on = self.item && e.evidence_id == self.item, dim = self.item && !on;
          var dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1, ux = dx / d, uy = dy / d;
          var x1 = a.x + ux * 24, y1 = a.y + uy * 24, x2 = b.x - ux * 26, y2 = b.y - uy * 26;
          var bend = 30 + pairs[key] * 14, mx = (x1 + x2) / 2 - uy * bend, my = (y1 + y2) / 2 + ux * bend;
          var len = Math.round(d * 1.15);
          svg += '<path d="M' + x1.toFixed(1) + " " + y1.toFixed(1) + " Q" + mx.toFixed(1) + " " + my.toFixed(1) + " " + x2.toFixed(1) + " " + y2.toFixed(1) + '" fill="none" ' +
            'stroke="' + (on ? "var(--amber)" : (e.acknowledged_at ? "var(--teal)" : "var(--amber)")) + '" stroke-width="' + (on ? 3 : 1.4) + '" opacity="' + (dim ? 0.12 : (on ? 1 : 0.55)) + '" ' +
            (e.acknowledged_at || on ? "" : 'stroke-dasharray="5 5" ') + 'marker-end="url(#' + (on ? "ahl" : "ah") + ')" class="net-edge" style="--len:' + len + ";--d:" + (k * 0.04).toFixed(2) + 's"><title>' +
            CC.esc(CC.evid(e.evidence_id) + ": " + e.from_name + " → " + e.to_name + " (" + e.purpose.toLowerCase() + ")") + "</title></path>";
        });
        this.nodes.forEach(function (o) {
          var p = pos[o.officer_id], involved = !self.item || self.edges.some(function (e) { return e.evidence_id == self.item && (e.from_officer_id == o.officer_id || e.to_officer_id == o.officer_id); });
          var lx = cx + (R + 44) * Math.cos(p.a), ly = cy + (R + 40) * Math.sin(p.a), anchor = Math.abs(Math.cos(p.a)) < 0.3 ? "middle" : (Math.cos(p.a) > 0 ? "start" : "end");
          svg += '<g opacity="' + (involved ? 1 : 0.25) + '"><circle cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="20" fill="var(--surface)" stroke="' + (ROLE_COLOR[o.role] || "var(--line-strong)") + '" stroke-width="2"/>' +
            '<text x="' + p.x.toFixed(1) + '" y="' + (p.y + 4).toFixed(1) + '" text-anchor="middle" style="font:600 11px var(--sans);fill:var(--text)">' + CC.esc(CC.initials(o.full_name)) + "</text>" +
            '<text x="' + lx.toFixed(1) + '" y="' + ly.toFixed(1) + '" text-anchor="' + anchor + '" style="font:500 11px var(--sans);fill:var(--text-2)">' + CC.esc(o.full_name) + "</text>" +
            '<text x="' + lx.toFixed(1) + '" y="' + (ly + 13).toFixed(1) + '" text-anchor="' + anchor + '" style="font:400 9px var(--mono);fill:var(--faint)">' + CC.esc(o.role + " · " + o.badge_no) + "</text></g>";
        });
        if (!n) svg += '<text x="' + cx + '" y="' + cy + '" text-anchor="middle" style="fill:var(--muted);font:13px var(--sans)">No hand-overs match these filters.</text>';
        this.$refs.net.innerHTML = svg + "</svg>";
      }
    };
  };
})();
