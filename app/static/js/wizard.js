/* Register Evidence — 5-stage wizard. One POST to /api/seizure = one database transaction. */
(function () {
  var KEY = "cc-wizard-draft";
  var PHYS = ["phone", "laptop", "hdd", "usb", "sim", "document"];
  var DIGI = ["forensic_image", "extracted_file", "cctv_export", "document"];
  var SAVED = ["step", "caseId", "kind", "etype", "title", "description", "place", "seizedAt", "sakshya", "barcode",
               "sealNo", "packaging", "condition", "holders", "witnessBadge"];
  function pad(n) { return String(n).padStart(2, "0"); }
  function nowLocal() { var d = new Date(); return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) + "T" + pad(d.getHours()) + ":" + pad(d.getMinutes()); }

  window.wizard = function (preselect) {
    return {
      labels: ["Investigation", "Item", "File or seal", "Witness", "Review"],
      TYPE_LABEL: WIZ.types, step: 1, caseQ: "", caseList: WIZ.cases, caseId: preselect, caseObj: null,
      kind: "PHYSICAL", etype: "phone", title: "", description: "", place: "", seizedAt: nowLocal(), sakshya: "", barcode: "",
      file: null, sha: "", glyphSvg: "", hashing: false, hashPct: 0, over: false, holders: ["", "", "", "", ""],
      sealNo: "", packaging: "", condition: "", witnessBadge: "", witnessPassword: "",
      uploading: false, uploadPct: 0, error: "", done: false, result: null, shares: [], shareIdx: 0, restored: false, committed: -1,
      nowLocal: nowLocal,

      init: function () {
        var self = this;
        try {
          var d = JSON.parse(localStorage.getItem(KEY) || "null");
          if (d && !preselect) { SAVED.forEach(function (k) { if (d[k] !== undefined) self[k] = d[k]; }); self.restored = true; }
        } catch (e) { /* ignore a corrupt draft */ }
        if (this.kind === "DIGITAL" && this.step > 2) this.step = 3;   // the file is never saved
        this.caseObj = this.caseList.filter(function (c) { return c.case_id == self.caseId; })[0] || null;
        if (preselect && this.caseObj) this.step = 2;
        SAVED.forEach(function (k) { self.$watch(k, function () { self.save(); }); });
      },
      save: function () { if (this.done) return; var d = {}, self = this; SAVED.forEach(function (k) { d[k] = self[k]; }); localStorage.setItem(KEY, JSON.stringify(d)); },
      discard: function () { localStorage.removeItem(KEY); location.href = location.pathname; },
      types: function () { return this.kind === "PHYSICAL" ? PHYS : DIGI; },
      setKind: function (k) { this.kind = k; if (this.types().indexOf(this.etype) < 0) this.etype = this.types()[0]; },
      findCases: function () {
        var self = this;
        CC.json("/api/cases?q=" + encodeURIComponent(this.caseQ)).then(function (d) { if (d.cases) self.caseList = d.cases; });
      },
      pickCase: function (c) { this.caseObj = c; },
      go: function (n) { this.step = n; this.error = ""; window.scrollTo({ top: 0, behavior: "smooth" }); },
      itemOk: function () { return this.title.trim().length >= 4 && this.description.trim().length >= 5 && this.place.trim().length >= 3 && !!this.seizedAt && this.seizedAt <= nowLocal(); },
      holdersFilled: function () { return this.holders.every(function (h) { return h !== "" && h !== null; }); },
      holdersOk: function () { return this.holdersFilled() && new Set(this.holders.map(String)).size === 5; },
      stage3Ok: function () { return this.kind === "DIGITAL" ? (!!this.sha && !this.hashing && this.holdersOk()) : (this.sealNo.trim().length >= 3 && this.packaging.trim().length >= 3 && this.condition.trim().length >= 3); },   // same rule as sp_register_evidence
      witnessOk: function () { var b = this.witnessBadge.trim().toUpperCase(); return b.length >= 3 && b !== WIZ.me && this.witnessPassword.length >= 1; },
      pick: function (f) {
        var self = this;
        if (!f) return;
        this.file = f; this.sha = ""; this.glyphSvg = ""; this.hashing = true; this.hashPct = 0;
        CC.sha256File(f, function (p) { self.hashPct = p; }).then(function (h) {
          self.sha = h; self.glyphSvg = CC.glyph(h, 84, "glyph draw"); self.hashing = false;
        }).catch(function () { self.hashing = false; CC.toast("Could not read that file. Choose it again.", "danger"); });
      },
      txnSteps: function () {
        var s = ["START TRANSACTION · check you are on the investigation team", "INSERT evidence (CHECK constraints, ENUM, FK to case_file)"];
        if (this.kind === "PHYSICAL") s.push("INSERT physical_seal (UNIQUE seal number)", "INSERT custody_record — you become the first holder");
        else s.push("INSERT key_share × 5 (only SHA-256 of each share)");
        s.push("INSERT seizure_witness · activate the item", "Triggers append to ledger_outbox · COMMIT");
        return s;
      },
      txnState: function (i) { if (this.committed < 0) return ""; return i < this.committed ? "pass" : (i === this.committed ? "run" : ""); },
      submit: function () {
        var self = this, fd = new FormData();
        var map = { case_id: this.caseId, kind: this.kind, evidence_type: this.etype, title: this.title, description: this.description,
          seizure_place: this.place, seized_at: this.seizedAt, sakshya_id: this.sakshya, malkhana_barcode: this.barcode,
          witness_badge: this.witnessBadge, witness_password: this.witnessPassword };
        Object.keys(map).forEach(function (k) { fd.append(k, map[k] == null ? "" : map[k]); });
        if (this.kind === "DIGITAL") {
          fd.append("file", this.file); fd.append("client_sha256", this.sha);
          this.holders.forEach(function (h) { fd.append("holders", h); });
        } else { fd.append("seal_no", this.sealNo); fd.append("packaging", this.packaging); fd.append("condition_note", this.condition); }
        this.uploading = true; this.uploadPct = 0; this.error = ""; this.committed = 0;
        var n = this.txnSteps().length, timer = setInterval(function () { if (self.committed < n - 1 && self.uploadPct >= 100) self.committed++; }, 160);
        CC.upload("/api/seizure", fd, function (p) { self.uploadPct = p; }).then(function (r) {
          clearInterval(timer); self.uploading = false;
          if (!r.ok) { self.committed = -1; self.error = r.error || "The server refused the registration."; self.witnessPassword = ""; return; }
          self.committed = n; self.witnessPassword = "";
          setTimeout(function () {
            self.result = r; self.shares = r.shares || []; self.shareIdx = 0; self.done = true;
            localStorage.removeItem(KEY); window.scrollTo({ top: 0, behavior: "smooth" });
          }, 450);
        });
      },
      shareText: function (s) {
        return "CustodyChain key share\nEvidence: " + CC.evid(this.result.evidence_id) + "\nShare " + s.index + " of 5\nHolder: " + s.holder_name +
          "\n\n" + s.share + "\n\nAny 3 of the 5 shares decrypt the file. Keep this slip private.\n";
      },
      copyShare: function (s) { if (navigator.clipboard) navigator.clipboard.writeText(s.share).then(function () { CC.toast("Share copied.", "success"); }); },
      downloadShare: function (s) { CC.download(CC.evid(this.result.evidence_id) + "-share-" + s.index + ".txt", this.shareText(s)); },
      nextShare: function () {
        if (this.shareIdx < this.shares.length - 1) { this.shareIdx++; return; }
        this.shares = []; this.result.shares = null;
      }
    };
  };
})();
