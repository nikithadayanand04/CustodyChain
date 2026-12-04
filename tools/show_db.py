"""Show what is inside MySQL and MongoDB, and the ledger working, for the live demo.

  python tools/show_db.py              snapshot: MySQL tables, newest custody rows, outbox, MongoDB ledger, anchors
  python tools/show_db.py --watch      live view: refreshes every 2 s so you can watch a transfer flow
                                       MySQL -> ledger_outbox -> MongoDB ledger -> anchors.jsonl
Read-only: it only runs SELECT / find queries.
"""
import hashlib, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import config, db  # noqa: E402

B, D, G, R, Y, C, X = "\033[1m", "\033[2m", "\033[32m", "\033[31m", "\033[33m", "\033[36m", "\033[0m"


def head(t): print(f"\n{B}{C}== {t} =={X}")


def table(rows, cols):
    if not rows:
        print(f"  {D}(none){X}"); return
    w = [max(len(str(c)), *(len(str(r.get(c, ""))[:60]) for r in rows)) for c in cols]
    print("  " + "  ".join(f"{B}{c:<{w[i]}}{X}" for i, c in enumerate(cols)))
    for r in rows:
        print("  " + "  ".join(f"{str(r.get(c, ''))[:60]:<{w[i]}}" for i, c in enumerate(cols)))


def q(sql, params=()):
    return db.query(sql, params, who="root")


def mysql_part(short=False):
    head(f"MySQL 8 · database '{config.MYSQL_DB}' (port {config.MYSQL_PORT})")
    if not short:
        rows = q("SELECT table_name AS t, table_rows AS approx_rows FROM information_schema.tables "
                 "WHERE table_schema=%s AND table_type='BASE TABLE' AND table_name NOT LIKE 'lab\\_%%' ORDER BY table_name",
                 (config.MYSQL_DB,))
        for r in rows:
            r["rows"] = q(f"SELECT COUNT(*) AS n FROM `{r['t']}`")[0]["n"]
        table(rows, ["t", "rows"])
        objs = q("SELECT (SELECT COUNT(*) FROM information_schema.views WHERE table_schema=%s) v,"
                 " (SELECT COUNT(*) FROM information_schema.routines WHERE routine_schema=%s) p,"
                 " (SELECT COUNT(*) FROM information_schema.triggers WHERE trigger_schema=%s) tr",
                 (config.MYSQL_DB,) * 3)[0]
        print(f"  views: {objs['v']}   procedures+functions: {objs['p']}   triggers: {objs['tr']}")
    head("Newest custody records (append-only, self-referencing chain)")
    table(q("SELECT c.custody_id, c.evidence_id, c.prev_custody_id AS prev, o.badge_no AS holder, c.purpose, "
            "DATE_FORMAT(c.received_at,'%d-%b %H:%i') AS received, "
            "IFNULL(DATE_FORMAT(c.released_at,'%d-%b %H:%i'),'(current holder)') AS released "
            "FROM custody_record c JOIN officer o ON o.officer_id = c.holder_officer_id WHERE o.badge_no NOT LIKE 'LAB-%' ORDER BY c.custody_id DESC LIMIT 5"),
          ["custody_id", "evidence_id", "prev", "holder", "purpose", "received", "released"])
    head("ledger_outbox (rows written by triggers, shipped by the worker)")
    pend = q("SELECT COUNT(*) n FROM ledger_outbox WHERE shipped_at IS NULL")[0]["n"]
    tot = q("SELECT COUNT(*) n FROM ledger_outbox")[0]["n"]
    print(f"  total {tot}   waiting to ship: {(G if pend == 0 else Y)}{pend}{X}")
    table(q("SELECT outbox_id, table_name, op, pk_value, DATE_FORMAT(created_at,'%H:%i:%s') AS created, "
            "IFNULL(DATE_FORMAT(shipped_at,'%H:%i:%s'),'PENDING') AS shipped FROM ledger_outbox "
            "ORDER BY outbox_id DESC LIMIT 5"), ["outbox_id", "table_name", "op", "pk_value", "created", "shipped"])


def mongo_part(short=False):
    m = db.mongo("root")
    hello = m.client.admin.command("hello")
    head(f"MongoDB replica set '{config.MONGO_RS}' · primary {hello.get('primary')}")
    if not short:
        for name in sorted(m.list_collection_names()):
            print(f"  {name:<20} {m[name].estimated_document_count():>6} documents")
    head("Ledger hash chain (newest 5 blocks) — hash = SHA-256(block incl. prev_hash)")
    blocks = list(m.ledger.find({}, {"_id": 0}).sort("seq", -1).limit(5))[::-1]
    for b in blocks:
        try:
            from app import integrity
            ok = integrity.entry_hash(b) == b["hash"]
        except Exception:
            ok = None
        mark = f"{G}MATCH{X}" if ok else (f"{R}MISMATCH{X}" if ok is False else "")
        print(f"  #{b['seq']:<5} {b.get('table',''):<16} {b.get('op',''):<6} pk {str(b.get('pk','')):<8} "
              f"prev {str(b.get('prev_hash',''))[:10]}…  hash {b['hash'][:10]}…  {mark}")
    for a, b in zip(blocks, blocks[1:]):
        if b.get("prev_hash") != a["hash"]:
            print(f"  {R}broken link between #{a['seq']} and #{b['seq']}{X}")
    head("External anchors (anchors/anchors.jsonl, written after each batch)")
    try:
        lines = open(config.ANCHORS_PATH).read().strip().splitlines()[-3:]
        for ln in lines:
            a = json.loads(ln); print(f"  seq {a['seq']:<6} head {a['head_hash'][:16]}…  at {a['ts'][:19]}")
    except FileNotFoundError:
        print(f"  {D}(no anchors yet — start the ledger worker){X}")


def main():
    watch = "--watch" in sys.argv
    if not watch:
        mysql_part(); mongo_part(); print(); return
    while True:
        os.system("clear")
        print(f"{B}CustodyChain · live ledger view{X}  {D}(refreshes every 2 s · Ctrl+C to stop){X}")
        mysql_part(short=True); mongo_part(short=True)
        time.sleep(2)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
