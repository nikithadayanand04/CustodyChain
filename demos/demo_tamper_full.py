"""Guarantee 4, strongest attacker — root on BOTH databases.

The attacker edits MySQL (as in demo_tamper.py) AND rewrites the MongoDB ledger so it
agrees, re-hashing every later block so the chain is internally consistent again.
Checks 1 and 3 now pass — but the external anchor (anchors/anchors.jsonl, also printed
on every court certificate) no longer matches, so Verify still fails. The offline
verifier reaches the same verdict without touching either database.
"""
import json
import sys
import tempfile
from pathlib import Path

from _common import config, db, print_verify, step, title
from app import integrity
from demos import tamper_lib
from tools.export_ledger import export
from tools.verify_offline import verify_files
from worker import ledger_worker


def main():
    title("Tamper demo 2 — root rewrites MySQL AND the MongoDB hash chain")
    ledger_worker.drain()
    rec = db.query_one("SELECT custody_id, evidence_id, holder_officer_id, holder_name FROM v_chain "
                       "WHERE released_at IS NOT NULL AND purpose = 'ANALYSIS' ORDER BY custody_id LIMIT 1")
    other = db.query_one("SELECT officer_id, full_name FROM v_officers WHERE role = 'ANALYST' AND officer_id <> %s "
                         "LIMIT 1", (rec["holder_officer_id"],))
    print(f"   custody #{rec['custody_id']} (item #{rec['evidence_id']}) — analysed by {rec['holder_name']}")
    step(f"1) MySQL: claim {other['full_name']} did the analysis")
    tamper_lib.mysql_direct_update("custody_record", "holder_officer_id = %s", "custody_id = %s",
                                   (other["officer_id"], rec["custody_id"]))
    step("2) MongoDB: rewrite the ledger to match and re-hash every later block")
    tamper_lib.ledger_rewrite_consistently("custody_record", rec["custody_id"], "holder_officer_id", other["officer_id"])
    step("Verify")
    print_verify(integrity.verify(rec["evidence_id"]))
    step("Independent check with tools/verify_offline.py (no database access)")
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "ledger.json"
        export(p)
        r = verify_files(p, config.ANCHORS_PATH)
        print(f"   chain failures: {len(r['chain_failures'])} · anchor failures: {len(r['anchor_failures'])}")
        for f in r["anchor_failures"][:2]:
            print(f"   - seq {f['seq']}: {f['message']}")
        print("   RESULT: " + ("consistent" if r["ok"] else "TAMPERING DETECTED"))
    if sys.stdin.isatty():
        input(f"   (open Verify integrity for item #{rec['evidence_id']} in the browser now — press Enter to restore) ")
    step("Restore both databases (rewrite back) so the demo can be repeated")
    tamper_lib.ledger_rewrite_consistently("custody_record", rec["custody_id"], "holder_officer_id",
                                           rec["holder_officer_id"], say=lambda *a: None)
    tamper_lib.mysql_direct_update("custody_record", "holder_officer_id = %s", "custody_id = %s",
                                   (rec["holder_officer_id"], rec["custody_id"]), say=lambda *a: None)
    print_verify(integrity.verify(rec["evidence_id"]))


if __name__ == "__main__":
    main()
