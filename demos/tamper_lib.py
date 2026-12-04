"""What an insider with full database credentials could do — used by the tamper demos
and the test suite to prove that Verify detects each attack."""
import mysql.connector
from pymongo import MongoClient

from app import config
from app.integrity import entry_hash


def root_mysql():
    user, pwd = config.MYSQL_USERS["root"]
    return mysql.connector.connect(host=config.MYSQL_HOST, port=config.MYSQL_PORT, user=user, password=pwd,
                                   database=config.MYSQL_DB, autocommit=True)


def root_mongo():
    return MongoClient(config.mongo_uri("root"))[config.MONGO_DB]


def _show_trigger(cur, name):
    cur.execute(f"SHOW CREATE TRIGGER {name}")
    row = cur.fetchone()
    return row[2]  # 'SQL Original Statement'


def mysql_direct_update(table, set_sql, where_sql, params=(), triggers=("trg_cr_before_update", "trg_ob_cr_upd"),
                        say=print):
    """As root: drop the guard + outbox triggers, edit the row, put the triggers back.
    Afterwards the schema looks untouched and no outbox/ledger entry was produced."""
    cn = root_mysql()
    cur = cn.cursor()
    saved = {t: _show_trigger(cur, t) for t in triggers}
    for t in triggers:
        cur.execute(f"DROP TRIGGER {t}")
        say(f"  [root] DROP TRIGGER {t}")
    cur.execute(f"UPDATE {table} SET {set_sql} WHERE {where_sql}", params)
    say(f"  [root] UPDATE {table} SET {set_sql} WHERE {where_sql}  -- {cur.rowcount} row(s) changed")
    for t, ddl in saved.items():
        cur.execute(ddl)
        say(f"  [root] re-created trigger {t}")
    cn.close()


def ledger_rewrite_consistently(table, pk, field, value, say=print):
    """As Mongo root: change the latest ledger snapshot of (table, pk) and re-hash every
    later block so that the chain is internally consistent again."""
    led = root_mongo().ledger
    target = led.find_one({"table": table, "pk": str(pk)}, sort=[("seq", -1)])
    if target is None:
        raise ValueError("no ledger entry for that row")
    entries = list(led.find({"seq": {"$gte": target["seq"]}}).sort("seq", 1))
    prev = entries[0]["prev_hash"]
    for e in entries:
        if e["seq"] == target["seq"]:
            e["row"][field] = value
        e["prev_hash"] = prev
        e["hash"] = entry_hash(e)
        led.update_one({"_id": e["_id"]}, {"$set": {"row": e["row"], "prev_hash": e["prev_hash"],
                                                    "hash": e["hash"]}})
        prev = e["hash"]
    say(f"  [mongo root] rewrote ledger block {target['seq']} ({table} {pk}.{field} = {value!r}) "
        f"and re-hashed {len(entries)} block(s) up to seq {entries[-1]['seq']}")
    return target["seq"]


def ledger_naive_edit(table, pk, field, value):
    led = root_mongo().ledger
    target = led.find_one({"table": table, "pk": str(pk)}, sort=[("seq", -1)])
    led.update_one({"_id": target["_id"]}, {"$set": {f"row.{field}": value}})
    return target["seq"]


def flip_byte_in_file(path, offset=20):
    data = bytearray(open(path, "rb").read())
    data[offset % len(data)] ^= 0xFF
    open(path, "wb").write(bytes(data))
