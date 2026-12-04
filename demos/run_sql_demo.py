"""Runs a .sql demo statement by statement as root and prints each result or error
(works without the mysql command-line client)."""
import sys

from _common import RED, RESET, bad, ok, root_conn, step, title
from scripts.setup import split_sql


def main(path):
    title(f"{path} (as MySQL root)")
    text = open(path).read()
    comments = {}
    last = None
    for line in text.splitlines():
        if line.startswith("-- ") and line[3:4].isdigit():
            last = line[3:]
        elif line.strip() and not line.startswith("--") and last:
            comments.setdefault(last, line.strip()[:40])
    cn = root_conn()
    cur = cn.cursor()
    labels = iter(list(comments))
    for stmt in split_sql(text):
        label = next(labels, "")
        step(label or stmt.splitlines()[0][:90])
        print("   " + " ".join(stmt.split())[:140])
        try:
            cur.execute(stmt)
            rows = cur.fetchall() if cur.with_rows else None
            if rows is not None:
                for r in rows:
                    ok(str(r))
            else:
                bad(f"{RED}statement was ALLOWED ({cur.rowcount} rows){RESET}")
        except Exception as exc:
            ok(f"refused — ERROR {getattr(exc, 'errno', '')} ({getattr(exc, 'sqlstate', '')}): {getattr(exc, 'msg', exc)}")
    cn.close()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "demos/demo_append_only.sql")
