/* Analyst forms: derived evidence and forensic report upload (both hash in the browser, then POST). */
(function () {
  function base(parentId) {
    return {
      file: null, clientHash: "", glyphSvg: "", hashPct: 0, hashing: false, busy: false, progress: 0, err: "", done: false,
      evidenceId: null, shares: [], shareIdx: 0, sharesDone: false, holders: ["", "", "", "", ""],
      pick: function (f) {
        var self = this; if (!f) return;
        this.file = f; this.clientHash = ""; this.hashing = true; this.hashPct = 0; this.err = "";
        CC.sha256File(f, function (p) { self.hashPct = p; }).then(function (h) { self.clientHash = h; self.glyphSvg = CC.glyph(h, 64, "glyph draw"); self.hashing = false; })
          .catch(function () { self.hashing = false; self.err = "Could not read that file."; });
      },
      holdersOk: function () { return this.holders.every(function (h) { return h !== ""; }) && new Set(this.holders.map(String)).size === 5; },
      post: function (url, fd) {
        var self = this; this.busy = true; this.err = ""; this.progress = 0;
        fd.append("file", this.file); fd.append("client_sha256", this.clientHash);
        this.holders.forEach(function (h) { fd.append("holders", h); });
        CC.upload(url, fd, function (p) { self.progress = p; }).then(function (r) {
          self.busy = false;
          if (!r.ok) { self.err = r.error; return; }
          self.done = true; self.evidenceId = r.evidence_id; self.shares = r.shares || []; self.shareIdx = 0;
        });
      },
      copyShare: function (s) { if (navigator.clipboard) navigator.clipboard.writeText(s.share).then(function () { CC.toast("Share copied.", "success"); }); },
      downloadShare: function (s) {
        CC.download(CC.evid(this.evidenceId) + "-share-" + s.index + ".txt", "CustodyChain key share\nEvidence: " + CC.evid(this.evidenceId) +
          "\nShare " + s.index + " of 5\nHolder: " + s.holder_name + "\n\n" + s.share + "\n\nAny 3 of the 5 shares decrypt the file. Keep this slip private.\n");
      },
      nextShare: function () { if (this.shareIdx < this.shares.length - 1) { this.shareIdx++; } else { this.shares = []; this.sharesDone = true; } }
    };
  }
  window.derived = function (parentId) {
    return Object.assign(base(parentId), {
      etype: "forensic_image", title: "", desc: "",
      submit: function () {
        var fd = new FormData(); fd.append("evidence_type", this.etype); fd.append("title", this.title); fd.append("description", this.desc);
        this.post("/api/derived/" + parentId, fd);
      }
    });
  };
  window.report = function (parentId, templates) {
    return Object.assign(base(parentId), {
      templates: templates, tool: Object.keys(templates)[0], version: "", findings: JSON.stringify(templates[Object.keys(templates)[0]], null, 2),
      jsonOk: function () { try { var o = JSON.parse(this.findings); return o && typeof o === "object" && !Array.isArray(o); } catch (e) { return false; } },
      submit: function () {
        var fd = new FormData(); fd.append("tool", this.tool); fd.append("tool_version", this.version); fd.append("findings", this.findings);
        this.post("/api/report/" + parentId, fd);
      }
    });
  };
})();
