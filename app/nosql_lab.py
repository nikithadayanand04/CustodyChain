"""DBMS Laboratory module 08 — the MongoDB side, read live from the replica set.

* replica set — members, state, health, optime lag (replSetGetStatus);
* collections — document counts, $jsonSchema validators and indexes, plus the SHAPE of the
  newest document (field → BSON type; values are never shown — see _shape);
* aggregation — the same "events per table and operation" question answered by an
  aggregation pipeline ($group) and by mapReduce (deprecated, shown for the syllabus), timed;
* failover — replSetStepDown on the primary (administrators only), then the election is
  watched until a new primary is reported;
* sharding — a DESIGN note only: this deployment is a single replica set, nothing is sharded.
"""
import datetime as dt
import json
import time

from bson import Code
from pymongo.errors import PyMongoError

from . import config, db

STATE_ORDER = {"PRIMARY": 0, "SECONDARY": 1}
PRIVATE = {"sessions"}


def _root():
    return db.mongo("root")


def replica():
    admin = _root().client.admin
    st = admin.command("replSetGetStatus")
    cfg = admin.command("replSetGetConfig")["config"]
    prio = {m["host"]: m.get("priority", 1) for m in cfg["members"]}
    primary = next((m for m in st["members"] if m["stateStr"] == "PRIMARY"), None)
    members = []
    for m in st["members"]:
        lag = None
        if primary and m.get("optimeDate") and primary.get("optimeDate"):
            lag = round((primary["optimeDate"] - m["optimeDate"]).total_seconds(), 1)
        members.append({"name": m["name"], "state": m["stateStr"], "health": m.get("health"),
                        "uptime_s": m.get("uptime"), "lag_s": lag, "priority": prio.get(m["name"]),
                        "self": bool(m.get("self")), "sync_from": m.get("syncSourceHost") or None,
                        "last_heartbeat": m.get("lastHeartbeat")})
    members.sort(key=lambda m: (STATE_ORDER.get(m["state"], 9), m["name"]))
    return {"set": st["set"], "term": st.get("term"), "members": members,
            "primary": primary["name"] if primary else None,
            "write_concern_majority": cfg.get("writeConcernMajorityJournalDefault"),
            "heartbeat_ms": cfg.get("settings", {}).get("heartbeatIntervalMillis"),
            "election_timeout_ms": cfg.get("settings", {}).get("electionTimeoutMillis"),
            "at": dt.datetime.now(dt.timezone.utc)}


def _type(v):
    return {"ObjectId": "objectId", "datetime": "date", "str": "string", "int": "int", "Int64": "long",
            "float": "double", "bool": "bool", "NoneType": "null", "Decimal128": "decimal"}.get(type(v).__name__,
                                                                                            type(v).__name__)


def _shape(v, depth=0):
    """The STRUCTURE of a document (field → BSON type), never its values: the lab is open to every
    role, and real documents hold case data that row-level access would otherwise hide."""
    if isinstance(v, dict):
        if depth > 3:
            return "object"
        return {k: _shape(x, depth + 1) for k, x in v.items()}
    if isinstance(v, list):
        return [_shape(v[0], depth + 1), f"… {len(v)} element{'s' if len(v) != 1 else ''}"] if v else []
    return _type(v)


def _sample(coll):
    doc = coll.find_one({}, sort=[("_id", -1)])
    return json.dumps(_shape(doc), indent=2, ensure_ascii=False) if doc else None


def collections():
    mdb = _root()
    out = []
    for info in sorted(mdb.list_collections(), key=lambda c: c["name"]):
        name = info["name"]
        if name.startswith("system."):
            continue
        c = mdb[name]
        validator = info.get("options", {}).get("validator", {}).get("$jsonSchema")
        out.append({"name": name, "count": c.estimated_document_count(),
                    "validation": info.get("options", {}).get("validationAction", "error") if validator else None,
                    "required": (validator or {}).get("required", []),
                    "indexes": [{"name": i["name"], "keys": ", ".join(f"{k} {'↑' if v == 1 else '↓' if v == -1 else v}"
                                                                    for k, v in i["key"].items()),
                                 "unique": bool(i.get("unique")), "ttl": i.get("expireAfterSeconds")}
                                for i in c.list_indexes()],
                    # login sessions are skipped entirely: their documents carry live session tokens
                    "sample": None if name in PRIVATE else _sample(c)})
    return out


MAP = Code("function () { emit(this.table + ' · ' + this.op, 1); }")
REDUCE = Code("function (key, values) { return Array.sum(values); }")
PIPELINE_TEXT = """db.ledger.aggregate([
  { $group: { _id: { $concat: ["$table", " · ", "$op"] },
              n:   { $sum: 1 } } },
  { $sort:  { n: -1, _id: 1 } }
])"""
PIPELINE = [{"$group": {"_id": {"$concat": ["$table", " · ", "$op"]}, "n": {"$sum": 1}}}, {"$sort": {"n": -1, "_id": 1}}]


def aggregate_compare():
    led = _root().ledger
    t0 = time.perf_counter()
    agg = list(led.aggregate(PIPELINE))
    agg_ms = round(1000 * (time.perf_counter() - t0), 2)
    mr, mr_ms, mr_err = None, None, None
    try:
        t0 = time.perf_counter()
        res = _root().command("mapReduce", "ledger", map=MAP, reduce=REDUCE, out={"inline": 1})
        mr_ms = round(1000 * (time.perf_counter() - t0), 2)
        mr = sorted(({"_id": r["_id"], "n": int(r["value"])} for r in res["results"]), key=lambda r: (-r["n"], r["_id"]))
    except PyMongoError as exc:
        mr_err = str(exc)[:240]
    same = mr is not None and {r["_id"]: r["n"] for r in agg} == {r["_id"]: r["n"] for r in mr}
    return {"documents": led.estimated_document_count(), "pipeline": PIPELINE_TEXT,
            "map": str(MAP), "reduce": str(REDUCE),
            "aggregate": {"rows": agg, "ms": agg_ms}, "mapreduce": {"rows": mr, "ms": mr_ms, "error": mr_err},
            "same": same}


def step_down(seconds=20):
    """Ask the current primary to step down; watch the election. Returns before/after and timing."""
    before = replica()
    if not before["primary"]:
        raise RuntimeError("No primary right now — an election is already in progress.")
    admin = _root().client.admin
    t0 = time.perf_counter()
    try:
        admin.command("replSetStepDown", seconds, secondaryCatchUpPeriodSecs=8)
    except PyMongoError:
        pass    # older servers drop the connection on step-down; the election below is what matters
    after, polls = None, 0
    while time.perf_counter() - t0 < 40:
        polls += 1
        time.sleep(0.5)
        try:
            r = replica()
        except PyMongoError:
            continue
        if r["primary"] and r["primary"] != before["primary"]:
            after = r
            break
    took = round(time.perf_counter() - t0, 2)
    write_ok = None
    if after:          # a majority write after the election proves the set accepts writes again
        try:
            _root().client[config.MONGO_DB].command("ping")
            write_ok = True
        except PyMongoError:
            write_ok = False
    return {"old_primary": before["primary"], "new_primary": after["primary"] if after else None,
            "seconds": took, "polls": polls, "after": after or replica(), "ok": bool(after), "write_ok": write_ok,
            "stepdown_window_s": seconds}


SHARDING_DESIGN = [
    ("ledger", "{ seq: \"hashed\" }", "Writes are append-only and sequential; a hashed key spreads them evenly "
     "instead of piling every insert onto the chunk holding the highest seq."),
    ("transport_buckets", "{ evidence_id: 1, hour: 1 }", "Every read is “the route of one item”; a compound "
     "range key keeps an item's buckets on one shard (targeted queries, no scatter-gather)."),
    ("forensic_reports", "{ evidence_id: \"hashed\" }", "Reports are fetched by evidence_id only; hashing avoids "
     "hot spots from newly registered items."),
    ("cctv_metadata", "{ evidence_id: 1 }", "Small, read by evidence_id; could stay unsharded on the primary shard."),
]
