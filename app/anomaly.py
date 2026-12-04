"""Access-anomaly scoring — an ASSISTIVE signal for auditors, never an automatic decision.

Input: the aggregate view v_access_daily (one row per officer per day: actions, refusals,
distinct items, downloads, off-hours actions, distinct IPs). An IsolationForest is fitted
on all officer-days; the days it isolates fastest are the most unusual. For each flagged
day the feature furthest above that officer's own median is reported as the reason, so an
auditor sees *why* it was flagged and can judge it.
"""
import statistics

from . import db

FEATURES = ["actions", "denied", "items", "downloads", "off_hours", "ips"]
LABELS = {"actions": "actions", "denied": "refused attempts", "items": "distinct items touched",
          "downloads": "downloads / exports", "off_hours": "actions between 21:00 and 07:00", "ips": "different IP addresses"}
MIN_ROWS = 12


def score(top=10):
    rows = db.query("SELECT * FROM v_access_daily ORDER BY day")
    if len(rows) < MIN_ROWS:
        return {"ok": False, "rows": len(rows), "min_rows": MIN_ROWS, "flags": [],
                "reason": f"Needs at least {MIN_ROWS} officer-days of activity; the log has {len(rows)}."}
    from sklearn.ensemble import IsolationForest
    X = [[float(r[f] or 0) for f in FEATURES] for r in rows]
    model = IsolationForest(n_estimators=200, contamination="auto", random_state=7).fit(X)
    scores = model.decision_function(X)        # < 0 → anomalous
    preds = model.predict(X)                   # -1 → outlier
    by_officer = {}
    for r in rows:
        by_officer.setdefault(r["officer_id"], []).append(r)
    flags = []
    for r, s, p in zip(rows, scores, preds):
        if p != -1:
            continue
        mine = by_officer[r["officer_id"]]
        reason, best = None, 0.0
        for f in FEATURES:
            med = statistics.median(float(x[f] or 0) for x in mine)
            spread = max(statistics.pstdev([float(x[f] or 0) for x in mine]), 1.0)
            z = (float(r[f] or 0) - med) / spread
            if z > best:
                best, reason = z, f
        flags.append({"officer_id": r["officer_id"], "full_name": r["full_name"], "badge_no": r["badge_no"],
                      "role": r["role"], "day": r["day"], "score": round(float(s), 3),
                      "features": {f: int(r[f] or 0) for f in FEATURES},
                      "reason": (f"{int(r[reason] or 0)} {LABELS[reason]} (usual for this officer: "
                                 f"{statistics.median(float(x[reason] or 0) for x in mine):g})") if reason
                      else "unusual combination of features"})
    flags.sort(key=lambda f: f["score"])
    return {"ok": True, "rows": len(rows), "flags": flags[:top], "flagged": len(flags),
            "model": "IsolationForest(n_estimators=200, contamination='auto')", "features": FEATURES}
