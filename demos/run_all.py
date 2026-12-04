"""Runs every demo end to end and records the output in demos/OUTPUTS.md.

    python demos/run_all.py            # needs `make run` for the GPS simulator step
"""
import datetime as dt
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
DEMOS = [
    ("Append-only history (as root)", [PY, "demos/run_sql_demo.py", "demos/demo_append_only.sql"]),
    ("Race: two simultaneous transfers + data_locks", [PY, "demos/demo_race.py"]),
    ("Deadlock detection", [PY, "demos/demo_deadlock.py"]),
    ("Tamper 1: root edits MySQL", [PY, "demos/demo_tamper.py"]),
    ("Tamper 2: root rewrites MySQL and the Mongo hash chain", [PY, "demos/demo_tamper_full.py"]),
    ("MapReduce vs aggregation pipeline", [PY, "demos/demo_mapreduce.py"]),
    ("GPS simulator with seal break", [PY, "demos/gps_simulator.py", "--seal-break", "--fast",
                                       "--base", os.environ.get("DEMO_BASE", "http://localhost:5050")]),
    ("Replica-set failover", [PY, "demos/demo_failover.py"]),
]


def main():
    env = dict(os.environ, NO_COLOR="1", PYTHONPATH=str(ROOT))
    parts = [f"# Demo outputs\n\nRecorded by `python demos/run_all.py` on {dt.datetime.now():%Y-%m-%d %H:%M} "
             f"against the seeded database (`make setup && make seed`).\n"]
    failed = 0
    for name, cmd in DEMOS:
        print(f"\n### {name}")
        r = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
        out = (r.stdout + (("\n" + r.stderr) if r.returncode else "")).rstrip()
        print(out)
        failed += r.returncode != 0
        parts.append(f"\n## {name}\n\n`{' '.join(c if not c.startswith('/') else 'python' for c in cmd)}`"
                     f"{' — exit code ' + str(r.returncode) if r.returncode else ''}\n\n```text\n{out}\n```\n")
    (ROOT / "demos" / "OUTPUTS.md").write_text("".join(parts))
    print(f"\nwrote demos/OUTPUTS.md ({len(DEMOS) - failed}/{len(DEMOS)} demos succeeded)")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
