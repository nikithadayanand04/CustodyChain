/* DBMS Laboratory — one Alpine component per module. Every number shown comes from the
   JSON the server returned for a real run; nothing here simulates database behaviour,
   except modules 04 and 06, which are labelled as theory engines. */
(function () {
  var wait = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var tick = function (ms) { return wait(reduced ? 0 : ms); };
  function fail(self, r) { self.error = (r && r.error) || "The experiment could not run."; CC.toast(self.error, "error"); }

  /* 01 ACID ------------------------------------------------------------ */
  window.acidLab = function () {
    return {
      failStep: 0, failKind: "SIGNAL", busy: false, r: null, error: null, steps: [], phase: "",
      kinds: { 1: "UNIQUE barcode", 2: "CHECK ck_times", 3: "FOREIGN KEY", 4: "ENUM value" },
      run: async function () {
        this.busy = true; this.error = null; this.r = null; this.phase = "running";
        this.steps = [];
        var r = await CC.json("/api/lab/acid", { method: "POST", body: { fail_step: +this.failStep, fail_kind: this.failKind } });
        if (r.ok === undefined || r._status >= 400 && !r.steps) { fail(this, r); this.busy = false; this.phase = ""; return; }
        for (var i = 0; i < r.steps.length; i++) {           // replay what the server reported, step by step
          var s = Object.assign({}, r.steps[i], { shown: r.steps[i].state === "skipped" ? "skipped" : (r.steps[i].state === "failed" ? "failed" : "done") });
          this.steps.push(s);
          await tick(s.state === "skipped" ? 120 : 380);
          if (s.state === "failed") break;
        }
        if (!r.ok) {                                          // rollback: undo the completed inserts in reverse
          this.phase = "rollback";
          for (var j = this.steps.length - 1; j >= 1; j--) {
            if (this.steps[j].shown === "done") { this.steps[j].shown = "undone"; await tick(260); }
          }
          for (var k = this.steps.length; k < r.steps.length; k++) { this.steps.push(Object.assign({}, r.steps[k], { shown: "skipped" })); }
        }
        this.r = r; this.phase = r.ok ? "committed" : "rolledback"; this.busy = false;
      },
      delta: function (key, when) { if (!this.r) return ""; var d = this.r.counts[when][key] - this.r.counts.before[key]; return d ? (d > 0 ? "+" + d : d) : "±0"; }
    };
  };

  /* 02 ER & schema ----------------------------------------------------- */
  window.schemaLab = function () {
    return {
      cat: null, error: null, sel: null, boxes: [], edges: [], W: 1200, H: 800, filter: "",
      load: async function () {
        var r = await CC.json("/api/lab/catalog");
        if (!r.tables) { fail(this, r); return; }
        this.cat = r; this.layout();
      },
      layout: function () {
        var names = Object.keys(this.cat.tables).filter(function (n) { return n.indexOf("lab_") !== 0; });
        var order = ["unit", "officer", "jurisdiction", "case_file", "case_assignment", "case_section", "legal_section",
          "evidence", "custody_record", "custody_ack", "physical_seal", "seizure_witness", "key_share", "correction",
          "court_submission", "integrity_check", "transport_vehicle", "access_log", "ledger_outbox", "backup_run", "lab_access_bench"];
        names.sort(function (a, b) { var ia = order.indexOf(a), ib = order.indexOf(b); return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.localeCompare(b); });
        var cols = 4, cw = 240, gap = 70, x0 = 24, y0 = 24, colY = [y0, y0, y0, y0], self = this, boxes = {};
        names.forEach(function (n, i) {
          var t = self.cat.tables[n], fkc = {}; t.fks.forEach(function (f) { f.columns.forEach(function (c) { fkc[c] = 1; }); });
          var shown = t.columns.filter(function (c) { return t.pk.indexOf(c.name) >= 0 || fkc[c.name]; });
          var rest = t.columns.length - shown.length;
          var h = 30 + shown.length * 15 + (rest ? 15 : 0) + 18;
          var c = i % cols, x = x0 + c * (cw + gap), y = colY[c];
          colY[c] += h + 34;
          boxes[n] = { name: n, x: x, y: y, w: cw, h: h, cols: shown.map(function (cc) { return { n: cc.name, pk: t.pk.indexOf(cc.name) >= 0, fk: !!fkc[cc.name], t: cc.type }; }),
            rest: rest, triggers: t.triggers.length, checks: t.checks.length };
        });
        var edges = [];
        names.forEach(function (n) {
          self.cat.tables[n].fks.forEach(function (f) {
            var a = boxes[n], b = boxes[f.ref_table]; if (!a || !b) return;
            var ay = a.y + 30 + Math.max(0, a.cols.findIndex(function (c) { return c.n === f.columns[0]; })) * 15 + 8;
            var by = b.y + 38, ax, bx;
            if (a === b) { ax = a.x + a.w; bx = a.x + a.w; edges.push({ from: n, to: f.ref_table, name: f.name, d: "M" + ax + "," + ay + " C" + (ax + 40) + "," + ay + " " + (bx + 40) + "," + by + " " + bx + "," + by, lx: ax + 8, ly: ay - 3, rx: bx + 8, ry: by - 3 }); return; }
            if (b.x > a.x) { ax = a.x + a.w; bx = b.x; } else if (b.x < a.x) { ax = a.x; bx = b.x + b.w; } else { ax = a.x + a.w; bx = b.x + b.w; }
            var mid = a.x === b.x ? ax + 34 : (ax + bx) / 2;
            edges.push({ from: n, to: f.ref_table, name: f.name, d: "M" + ax + "," + ay + " C" + mid + "," + ay + " " + mid + "," + by + " " + bx + "," + by,
              lx: ax + (bx >= ax ? 5 : -12), ly: ay - 3, rx: bx + (bx >= ax ? -10 : 4), ry: by - 3 });
          });
        });
        this.boxes = Object.values(boxes); this.edges = edges;
        this.W = x0 * 2 + cols * cw + (cols - 1) * gap; this.H = Math.max.apply(null, colY) + 10;
      },
      get svg() {                         // built as a string: Alpine <template> loops do not work inside <svg>
        var self = this, E = CC.esc, out = [];
        this.edges.forEach(function (e) {
          var on = self.edgeOn(e), cls = "rel" + (self.sel && on ? " hl" : "") + (on ? "" : " dim");
          out.push('<g><path class="' + cls + '" d="' + e.d + '"></path>' + (on ? '<text class="card" x="' + e.lx + '" y="' + e.ly + '">N</text><text class="card" x="' + e.rx + '" y="' + e.ry + '">1</text>' : "") + "</g>");
        });
        this.boxes.forEach(function (b) {
          var g = ['<g class="ent' + (self.sel === b.name ? " sel" : "") + (self.related(b.name) ? "" : " dim") + '" data-t="' + E(b.name) + '" tabindex="0" role="button" aria-label="table ' + E(b.name) + '">',
            '<rect class="box" x="' + b.x + '" y="' + b.y + '" width="' + b.w + '" height="' + b.h + '" rx="8"></rect>',
            '<rect class="hd" x="' + (b.x + 1) + '" y="' + (b.y + 1) + '" width="' + (b.w - 2) + '" height="24" rx="7"></rect>',
            '<text x="' + (b.x + 10) + '" y="' + (b.y + 17) + '">' + E(b.name) + "</text>",
            '<text class="tr" x="' + (b.x + b.w - 10) + '" y="' + (b.y + 17) + '" text-anchor="end">' + (b.triggers ? "⚡" + b.triggers : "") + (b.checks ? " ✓" + b.checks : "") + "</text>"];
          b.cols.forEach(function (c, i) {
            g.push('<text class="col' + (c.pk ? " pk" : c.fk ? " fkc" : "") + '" x="' + (b.x + 10) + '" y="' + (b.y + 42 + i * 15) + '">' + (c.pk ? "PK  " : c.fk ? "FK  " : "") + E(c.n) + "</text>");
          });
          if (b.rest) g.push('<text class="col" x="' + (b.x + 10) + '" y="' + (b.y + 42 + b.cols.length * 15) + '">+ ' + b.rest + " more columns</text>");
          out.push(g.join("") + "</g>");
        });
        return out.join("");
      },
      pickEnt: function (ev) { var g = ev.target.closest("[data-t]"); if (!g) return; var n = g.getAttribute("data-t"); this.sel = this.sel === n ? null : n; },
      related: function (n) { if (!this.sel) return true; if (n === this.sel) return true; var s = this.sel; return this.edges.some(function (e) { return (e.from === s && e.to === n) || (e.to === s && e.from === n); }); },
      edgeOn: function (e) { return !this.sel || e.from === this.sel || e.to === this.sel; },
      get t() { return this.sel && this.cat ? this.cat.tables[this.sel] : null; },
      refBy: function () { var s = this.sel, out = []; if (!s) return out; var cat = this.cat; Object.keys(cat.tables).forEach(function (n) { cat.tables[n].fks.forEach(function (f) { if (f.ref_table === s) out.push(n + "." + f.columns.join(",")); }); }); return out; },
      get viewList() { var f = this.filter.toLowerCase(); return (this.cat ? this.cat.views : []).filter(function (v) { return !f || v.indexOf(f) >= 0; }); }
    };
  };

  /* 03 Relational algebra ↔ SQL --------------------------------------- */
  window.queryLab = function (queries) {
    return {
      qs: queries, cur: queries[0], busy: false, r: null, error: null,
      pick: function (q) { this.cur = q; this.r = null; this.error = null; this.run(); },
      run: async function () {
        this.busy = true; this.error = null;
        var r = await CC.json("/api/lab/queries/" + this.cur[0], { method: "POST", body: {} });
        this.busy = false;
        if (!r.ok) { fail(this, r); return; }
        this.r = r;
      },
      csv: function () {
        if (!this.r) return;
        var esc = function (v) { v = v == null ? "" : String(v); return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v; };
        var lines = [this.r.columns.map(esc).join(",")].concat(this.r.rows.map(function (row) { return row.map(esc).join(","); }));
        var a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv" }));
        a.download = "query-" + this.cur[0] + ".csv"; a.click(); URL.revokeObjectURL(a.href);
      }
    };
  };

  /* 04 Normalization --------------------------------------------------- */
  window.normLab = function (examples) {
    return {
      ex: examples, i: 0, attrs: examples[0].attrs, fds: examples[0].fds, closureOf: examples[0].closure_of,
      r: null, error: null, busy: false,
      load: function (i) { this.i = i; var e = this.ex[i]; this.attrs = e.attrs; this.fds = e.fds; this.closureOf = e.closure_of; this.run(); },
      run: async function () {
        this.busy = true; this.error = null;
        var r = await CC.json("/api/lab/normalization", { method: "POST", body: { attrs: this.attrs, fds: this.fds, closure_of: this.closureOf } });
        this.busy = false;
        if (!r.ok) { this.error = r.error; this.r = null; return; }
        this.r = r;
      },
      level: function (nf) { var order = ["1NF", "2NF", "3NF", "BCNF"]; return this.r ? order.indexOf(this.r.nf) >= order.indexOf(nf) : false; }
    };
  };

  /* 05 Indexing -------------------------------------------------------- */
  window.indexLab = function () {
    return {
      officer: 42, busy: false, r: null, error: null, showPlan: "",
      run: async function () {
        this.busy = true; this.error = null;
        var r = await CC.json("/api/lab/indexing", { method: "POST", body: { officer_id: +this.officer } });
        this.busy = false;
        if (!r.indexed) { fail(this, r); return; }
        this.r = null; await tick(30); this.r = r;
      },
      pct: function (k) { if (!this.r) return 0; var m = Math.max(this.r.indexed.median_ms, this.r.full_scan.median_ms, this.r.prefix.median_ms); return Math.max(2, Math.round(this.r[k].median_ms / m * 100)); },
      speedup: function () { return this.r ? (this.r.full_scan.median_ms / Math.max(this.r.indexed.median_ms, 0.001)).toFixed(0) : ""; }
    };
  };

  /* 06 Schedules ------------------------------------------------------- */
  window.schedLab = function (examples) {
    return {
      ex: examples, text: examples[0][1], r: null, error: null, busy: false,
      load: function (i) { this.text = this.ex[i][1]; this.run(); },
      run: async function () {
        this.busy = true; this.error = null;
        var r = await CC.json("/api/lab/schedules", { method: "POST", body: { schedule: this.text } });
        this.busy = false;
        if (!r.ok) { this.error = r.error; this.r = null; return; }
        this.r = r;
      },
      get nodes() {
        if (!this.r) return [];
        var t = this.r.transactions, n = t.length, cx = 160, cy = 130, R = n > 1 ? 92 : 0;
        return t.map(function (x, i) { var a = -Math.PI / 2 + 2 * Math.PI * i / n; return { t: x, x: cx + R * Math.cos(a), y: cy + R * Math.sin(a) }; });
      },
      get gedges() {
        if (!this.r) return [];
        var pos = {}; this.nodes.forEach(function (p) { pos[p.t] = p; });
        var cyc = this.r.cycle || [], inCyc = {};
        for (var i = 0; i + 1 < cyc.length; i++) inCyc[cyc[i] + ">" + cyc[i + 1]] = 1;
        var es = this.r.edges, out = [];
        es.forEach(function (e) {
          var a = pos[e[0]], b = pos[e[1]], dx = b.x - a.x, dy = b.y - a.y, L = Math.hypot(dx, dy) || 1;
          var both = es.some(function (f) { return f[0] === e[1] && f[1] === e[0]; });
          var ox = both ? -dy / L * 12 : 0, oy = both ? dx / L * 12 : 0;
          var x1 = a.x + dx / L * 24 + ox, y1 = a.y + dy / L * 24 + oy, x2 = b.x - dx / L * 28 + ox, y2 = b.y - dy / L * 28 + oy;
          out.push({ d: "M" + x1 + "," + y1 + " L" + x2 + "," + y2, cyc: !!inCyc[e[0] + ">" + e[1]], lx: (x1 + x2) / 2 + ox, ly: (y1 + y2) / 2 + oy, label: "" });
        });
        var self = this;
        out.forEach(function (o, i) { var e = es[i]; o.label = Array.from(new Set(self.r.conflicts.filter(function (c) { return c.edge === "T" + e[0] + " → T" + e[1]; }).map(function (c) { return c.type; }))).join(" "); });
        return out;
      },
      get graphSvg() {
        var E = CC.esc, out = [];
        this.gedges.forEach(function (e) {
          out.push('<g><path class="ge' + (e.cyc ? " cyc" : "") + '" d="' + e.d + '" marker-end="url(#' + (e.cyc ? "arrc" : "arr") + ')"></path><text class="gl" x="' + e.lx + '" y="' + (e.ly - 4) + '" text-anchor="middle">' + E(e.label) + "</text></g>");
        });
        this.nodes.forEach(function (n) {
          out.push('<g class="gn"><circle cx="' + n.x + '" cy="' + n.y + '" r="22"></circle><text x="' + n.x + '" y="' + (n.y + 5) + '" text-anchor="middle">T' + n.t + "</text></g>");
        });
        return '<defs><marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="var(--muted)"/></marker>' +
          '<marker id="arrc" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="var(--red)"/></marker></defs>' + out.join("");
      },
      cell: function (op, t) { return op.t === t ? op.text : ""; },
      opClass: function (op) { return op.kind === "w" ? "op-w" : op.kind === "c" ? "op-c" : op.kind === "a" ? "op-a" : ""; },
      conflictOp: function (op) { return this.r && this.r.conflicts.some(function (c) { return c.first === op.text || c.second === op.text; }); }
    };
  };

  /* 07 Concurrency ----------------------------------------------------- */
  window.concLab = function () {
    return {
      busy: false, r: null, error: null,
      run: async function () {
        this.busy = true; this.error = null; this.r = null;
        var r = await CC.json("/api/lab/concurrency", { method: "POST", body: {} });
        this.busy = false;
        if (!r.phase_a) { fail(this, r); return; }
        this.r = r;
      },
      get span() { if (!this.r) return 1; var ev = this.r.phase_a.events; return Math.max(ev[ev.length - 1].t, 1); },
      lane: function (l) { return this.r ? this.r.phase_a.events.filter(function (e) { return e.lane === l; }) : []; },
      left: function (e) { return (8 + e.t / this.span * 84).toFixed(1) + "%"; }
    };
  };

  /* 08 NoSQL ----------------------------------------------------------- */
  window.nosqlLab = function () {
    return {
      st: null, error: null, agg: null, aggBusy: false, fo: null, foBusy: false, open: null,
      load: async function () {
        var r = await CC.json("/api/lab/nosql");
        if (!r.ok) { fail(this, r); return; }
        this.st = r;
      },
      aggregate: async function () {
        this.aggBusy = true;
        var r = await CC.json("/api/lab/nosql/aggregate", { method: "POST", body: {} });
        this.aggBusy = false;
        if (!r.ok) { fail(this, r); return; }
        this.agg = r;
      },
      failover: async function () {
        var p = this.st && this.st.replica.primary;
        if (!(await CC.confirm("Step down the current primary (" + p + ")? The replica set will hold an election; writes pause for a few seconds and the application retries them automatically.", "Step down primary"))) return;
        this.foBusy = true; this.fo = null;
        var r = await CC.json("/api/lab/nosql/failover", { method: "POST", body: {} });
        this.foBusy = false;
        if (!r.old_primary) { fail(this, r); return; }
        this.fo = r; this.st.replica = r.after;
        CC.toast(r.ok ? "New primary elected: " + r.new_primary + " (" + r.seconds + " s)" : "No new primary within 40 s — check the replica set.", r.ok ? "success" : "error");
      },
      mx: function (rows) { return rows && rows.length ? Math.max.apply(null, rows.map(function (r) { return r.n; })) : 1; }
    };
  };

  /* 09 Audit & hash chain ---------------------------------------------- */
  window.auditLab = function () {
    return {
      d: null, error: null, lit: -1, rep: null, vBusy: false, shown: 0,
      load: async function () {
        var r = await CC.json("/api/lab/audit");
        if (!r.blocks) { fail(this, r); return; }
        this.d = r;
        for (var i = 0; i < r.blocks.length; i++) { this.lit = i; await tick(70); }
      },
      verify: async function () {
        this.vBusy = true; this.rep = null; this.shown = 0;
        var r = await CC.json("/api/lab/verify", { method: "POST", body: {} });
        this.vBusy = false;
        if (!r.steps) { fail(this, r); return; }
        this.rep = r;
        for (var i = 1; i <= r.steps.length; i++) { await tick(350); this.shown = i; }
      },
      short: function (h) { return h ? h.slice(0, 10) + "…" + h.slice(-6) : "—"; }
    };
  };

  /* 10 Security -------------------------------------------------------- */
  window.securityLab = function () {
    return {
      busy: false, probes: null, error: null,
      run: async function () {
        this.busy = true; this.probes = null;
        var r = await CC.json("/api/lab/security", { method: "POST", body: {} });
        this.busy = false;
        if (!r.probes) { fail(this, r); return; }
        this.probes = [];
        for (var i = 0; i < r.probes.length; i++) { this.probes.push(r.probes[i]); await tick(200); }
      }
    };
  };
})();
