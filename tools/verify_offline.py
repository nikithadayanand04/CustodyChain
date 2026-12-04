"""Independent, offline verification of an exported ledger — no database access.

A court (or any third party) receives two files:
  ledger.json   — exported with `python tools/export_ledger.py` (or the Audit page)
  anchors.jsonl — the external anchors file
and optionally the anchor printed on a certificate (seq + head hash / QR code).

    python tools/verify_offline.py ledger.json anchors.jsonl [--anchor SEQ:HASH]

It recomputes every block hash, every prev-hash link, and checks each anchor and
the certificate anchor against the ledger. Exit code 0 = consistent, 1 = tampering.
Only the Python standard library and app/integrity.py are needed.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.integrity import check_anchors, check_chain, read_anchors  # noqa: E402


def verify_files(ledger_path, anchors_path, certificate_anchor=None):
    entries = json.loads(Path(ledger_path).read_text())
    entries.sort(key=lambda e: e["seq"])
    anchors = read_anchors(anchors_path)
    ok1, f1, _ = check_chain(entries)
    ok2, f2, notes = check_anchors(entries, anchors)
    f3 = []
    if certificate_anchor:
        seq, h = certificate_anchor
        match = next((e for e in entries if e["seq"] == seq), None)
        if match is None or match["hash"] != h:
            f3.append({"seq": seq, "message": f"Certificate anchor {seq}:{h[:16]}… does not match the ledger",
                       "expected": h, "found": match["hash"] if match else None})
    return {"ok": ok1 and ok2 and not f3, "blocks": len(entries), "anchors": len(anchors),
            "chain_failures": f1, "anchor_failures": f2, "certificate_failures": f3, "notes": notes}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ledger")
    ap.add_argument("anchors")
    ap.add_argument("--anchor", help="SEQ:HEAD_HASH printed on a certificate")
    args = ap.parse_args()
    cert = None
    if args.anchor:
        s, h = args.anchor.split(":", 1)
        cert = (int(s), h.strip())
    r = verify_files(args.ledger, args.anchors, cert)
    print(f"Ledger blocks : {r['blocks']}")
    print(f"Anchors       : {r['anchors']}")
    for title, key in (("Hash chain", "chain_failures"), ("Anchors", "anchor_failures"),
                       ("Certificate anchor", "certificate_failures")):
        fails = r[key]
        if key == "certificate_failures" and not cert:
            continue
        print(f"{title:<14}: {'OK' if not fails else 'FAILED'}")
        for f in fails[:10]:
            print(f"   - seq {f.get('seq')}: {f['message']}")
    for n in r["notes"]:
        print(f"note: {n}")
    print("RESULT: " + ("ledger is consistent with its anchors" if r["ok"] else "TAMPERING DETECTED"))
    sys.exit(0 if r["ok"] else 1)


if __name__ == "__main__":
    main()
