# NoSQL design (MongoDB)

## Why MongoDB next to MySQL

| Need | Why a document store fits |
|---|---|
| **Polymorphic forensic reports** — Cellebrite, Autopsy, FTK and custom scripts each produce a differently shaped `findings` object | One collection, one document per report; `$jsonSchema` validates only the common fields (evidence_id, tool, tool_version, analyst_id, report_sha256, created_at). In MySQL this would be an EAV table or a table per tool. |
| **Write-heavy, time-ordered GPS** — one ping per vehicle per minute | Bucket pattern turns 60 inserts into 60 cheap in-place `$push` updates of one document per hour; a `2dsphere` index supports geo queries. |
| **Separate trust domain for the ledger** | The hash-chained ledger lives in a different database engine with different credentials: the web app's Mongo user has **no** privileges on it, the worker may only `insert`+`find`. Compromising one database's admin account does not silently rewrite the other. |
| **Sessions with expiry** | Key–value documents with a TTL index — the server deletes idle sessions itself. |

Relational data that needs constraints, joins and transactions (cases, items, custody, corrections)
stays in MySQL.

## Collections and aggregate design

### `transport_buckets` — bucket pattern
```json
{ "evidence_id": 20, "custody_id": 33, "hour": ISODate("2026-11-02T17:00Z"), "vehicle": "KA-01-G-4521",
  "count": 7, "seal_broken": true,
  "points": [ { "t": ISODate(…), "loc": { "type": "Point", "coordinates": [77.5880, 12.9690] }, "seal_intact": true }, … ] }
```
* Aggregate = one transport leg-hour; written with
  `update_one({custody_id, hour, count: {$lt: 60}}, {$push, $inc: {count: 1}, $max: {seal_broken}}, upsert=True)`.
* Unique index `{custody_id: 1, hour: 1}` — a full bucket cannot be duplicated; the 61st ping in an hour is refused (HTTP 429).
* `2dsphere` index on `points.loc`; `$max` keeps a bucket-level `seal_broken` flag so the dashboard does not unwind points.
* Read pattern: "route of this leg" = 1–3 documents instead of hundreds of rows.

### `forensic_reports` — polymorphic
Common fields + `findings` whose shape depends on `tool` (see `app/actions.py: TOOL_TEMPLATES`). The report
file itself is a hashed, encrypted DIGITAL evidence row in MySQL (`report_evidence_id`), so it appears in the
provenance tree and in the ledger.

### `ledger` — hash chain
`{seq, ts, table, op, pk, row, prev_hash, hash}`, `hash = SHA-256(prev_hash ‖ canonical_json(entry − hash))`.
Unique `{seq: 1}` makes outbox replay idempotent; `{table, pk, seq}` serves "latest snapshot of a row".
Writes use `writeConcern: majority`, so an acknowledged block survives the loss of any one replica.

### `sessions` — key–value
`{_id: token, officer_id, expires_at}` with TTL index `expireAfterSeconds: 0` on `expires_at`;
every request slides `expires_at` 15 minutes forward.

## Replication

Replica set `rs0` with three data-bearing members (Docker: `coc-mongo1..3`; no-Docker: three local
`mongod`s on 27031–27033), internal authentication with a **keyFile**, client authentication with
SCRAM users. Member 0 has priority 2 so the normal primary is predictable. Majority = 2 of 3, so the set
tolerates one failed node with no data loss for majority-acknowledged writes; elections take seconds
(`demos/demo_failover.py`). Reads go to the primary (read-your-writes for the UI).

## Sharding design for state scale (not deployed in the pilot)

| Collection | Shard key | Reason |
|---|---|---|
| `transport_buckets` | `{evidence_id: "hashed"}` | Writes from thousands of vehicles spread evenly across shards; a leg's buckets live on one shard (all queries are by evidence/custody). A monotonically increasing key like `hour` would send all writes to one "hot" shard. |
| `forensic_reports` | `{evidence_id: "hashed"}` | Even distribution; every lookup is by evidence. |
| `sessions` | `{_id: "hashed"}` | Random tokens, point lookups only. |
| `ledger` | **unsharded** (primary shard) | The hash chain needs one global total order — each block's hash depends on the previous block. Splitting it across shards would need a distributed sequence and cross-shard ordering, defeating the design. Volume is modest (one block per committed change) and it is append-only, so a single replica set comfortably holds a state's ledger; for more, partition by **district** into independent chains, each with its own anchor. |

Config servers (3-member replica set) and `mongos` routers would front the shards; the application
code does not change because all queries already include the shard key.

## MapReduce vs aggregation pipeline

`demos/demo_mapreduce.py` counts broken-seal pings per driver/vehicle twice: an explicit map → shuffle →
reduce over the bucket documents in Python, and the equivalent `$unwind → $match → $group` pipeline that
runs inside MongoDB. The pipeline is the modern replacement for MongoDB's deprecated `mapReduce` command.
