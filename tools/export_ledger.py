"""Export the MongoDB ledger to a JSON file for offline verification.

    python tools/export_ledger.py ledger.json
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.integrity import load_ledger  # noqa: E402


def export(path):
    entries = load_ledger(db.mongo("auditor"))
    Path(path).write_text(json.dumps(entries, indent=1, ensure_ascii=False))
    return len(entries)


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "ledger_export.json"
    print(f"exported {export(out)} ledger blocks to {out}")
