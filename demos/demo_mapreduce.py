"""Unit V (NoSQL) — MapReduce vs the aggregation pipeline over the GPS buckets.

Question: how many GPS pings reported a BROKEN SEAL, per transport driver and per vehicle?
  1) explicit map -> shuffle -> reduce in Python over the bucket documents
  2) the equivalent MongoDB $unwind / $match / $group pipeline (runs inside the server)
The driver of a leg comes from MySQL (custody_record.holder_officer_id), so both results
are joined to officer names at the end — a polyglot query.
"""
from collections import defaultdict

from _common import db, ok, step, title


def main():
    title("MapReduce vs aggregation pipeline — seal breaks per driver / vehicle")
    buckets = list(db.mongo("app").transport_buckets.find({}, {"_id": 0, "custody_id": 1, "vehicle": 1, "points.seal_intact": 1}))
    drivers = {r["custody_id"]: r["holder_name"] for r in db.query("SELECT custody_id, holder_name FROM v_chain "
                                                                   "WHERE purpose = 'TRANSPORT'")}
    step(f"{len(buckets)} bucket documents (one per transport leg per hour)")

    # ---- 1. MapReduce by hand ----
    def map_fn(doc):                      # emit (key, 1) for every broken-seal point
        for p in doc["points"]:
            if not p["seal_intact"]:
                yield ("driver", drivers.get(doc["custody_id"], f"custody {doc['custody_id']}")), 1
                yield ("vehicle", doc.get("vehicle", "?")), 1
            yield ("total", "pings"), 1

    mapped = [kv for d in buckets for kv in map_fn(d)]
    shuffled = defaultdict(list)          # shuffle: group values by key
    for k, v in mapped:
        shuffled[k].append(v)
    reduced = {k: sum(vs) for k, vs in shuffled.items()}   # reduce: sum per key
    print(f"   map emitted {len(mapped)} pairs -> shuffle produced {len(shuffled)} keys -> reduce")

    # ---- 2. aggregation pipeline ----
    pipeline = [
        {"$unwind": "$points"},
        {"$facet": {
            "total": [{"$count": "n"}],
            "by_custody": [{"$match": {"points.seal_intact": False}},
                           {"$group": {"_id": "$custody_id", "breaks": {"$sum": 1}}}],
            "by_vehicle": [{"$match": {"points.seal_intact": False}},
                           {"$group": {"_id": "$vehicle", "breaks": {"$sum": 1}}}, {"$sort": {"breaks": -1}}],
        }}]
    agg = list(db.mongo("app").transport_buckets.aggregate(pipeline))[0]
    by_driver = defaultdict(int)
    for r in agg["by_custody"]:
        by_driver[drivers.get(r["_id"], f"custody {r['_id']}")] += r["breaks"]
    print("   pipeline: $unwind points -> $facet{ $match seal_intact=false -> $group by custody_id / vehicle }")

    step("Results side by side")
    print(f"   {'key':<34}{'MapReduce':>10}{'$group':>10}")
    total_agg = agg["total"][0]["n"] if agg["total"] else 0
    print(f"   {'all pings':<34}{reduced.get(('total', 'pings'), 0):>10}{total_agg:>10}")
    for name in sorted(set(k[1] for k in reduced if k[0] == "driver") | set(by_driver)):
        print(f"   {'driver: ' + name:<34}{reduced.get(('driver', name), 0):>10}{by_driver.get(name, 0):>10}")
    vehicles = {r["_id"]: r["breaks"] for r in agg["by_vehicle"]}
    for v in sorted(set(k[1] for k in reduced if k[0] == "vehicle") | set(vehicles)):
        print(f"   {'vehicle: ' + str(v):<34}{reduced.get(('vehicle', v), 0):>10}{vehicles.get(v, 0):>10}")
    same = all(reduced.get(("driver", n), 0) == c for n, c in by_driver.items()) and \
        all(reduced.get(("vehicle", v), 0) == c for v, c in vehicles.items())
    ok("both methods agree" if same else "MISMATCH between the two methods")


if __name__ == "__main__":
    main()
