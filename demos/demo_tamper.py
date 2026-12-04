"""Guarantee 4 — tamper evidence against a database administrator.

As MySQL root we drop the protecting triggers (including the outbox trigger, so no
ledger entry is produced), change who held an item, and put the triggers back —
the schema looks untouched. Verify still names the exact row, field and ledger seq.
Finally the original value is restored the same way and Verify passes again.
"""
import sys

from _common import db, print_verify, step, title
from app import integrity
from demos import tamper_lib
from worker import ledger_worker


def main():
    title("Tamper demo 1 — a root user edits MySQL directly")
    ledger_worker.drain()
    rec = db.query_one("SELECT c.custody_id, c.evidence_id, c.holder_officer_id, c.holder_name FROM v_chain c "
                       "WHERE c.released_at IS NOT NULL AND c.purpose = 'STORAGE' ORDER BY c.custody_id LIMIT 1")
    other = db.query_one("SELECT officer_id, full_name FROM v_officers WHERE role = 'IO' AND officer_id <> %s "
                         "ORDER BY officer_id DESC LIMIT 1", (rec["holder_officer_id"],))
    print(f"   custody #{rec['custody_id']} of item #{rec['evidence_id']} was held by {rec['holder_name']}")
    step("Verify before tampering")
    print_verify(integrity.verify(rec["evidence_id"]))
    step(f"As root: make it look as if {other['full_name']} held the item")
    tamper_lib.mysql_direct_update("custody_record", "holder_officer_id = %s", "custody_id = %s",
                                   (other["officer_id"], rec["custody_id"]))
    ledger_worker.drain()
    step("Verify after tampering")
    print_verify(integrity.verify(rec["evidence_id"]))
    if sys.stdin.isatty():
        input(f"   (open Verify integrity for item #{rec['evidence_id']} in the browser now — press Enter to restore) ")
    step("Restore the original value (same root technique) so the demo can be repeated")
    tamper_lib.mysql_direct_update("custody_record", "holder_officer_id = %s", "custody_id = %s",
                                   (rec["holder_officer_id"], rec["custody_id"]), say=lambda *a: None)
    print_verify(integrity.verify(rec["evidence_id"]))


if __name__ == "__main__":
    main()
