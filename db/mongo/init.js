// =====================================================================
// CustodyChain — db/mongo/init.js  (mongosh, run as root against rs0)
// Same definitions as db/mongo/schema.py (used by `make setup` without mongosh).
//
//  transport_buckets : BUCKET PATTERN — one doc per (custody_id, hour), max 60 GPS
//                      points, upserted with $push + $inc; 2dsphere index on points
//  forensic_reports  : POLYMORPHIC documents — each tool has its own `findings` shape;
//                      $jsonSchema validates only the common fields
//  ledger            : hash-chained, append-only copy of every committed MySQL change;
//                      unique {seq} makes outbox replay idempotent
//  sessions          : key-value store with a TTL index (idle session expiry)
// =====================================================================
const dbname = "custodychain";
const env = (k, d) => (typeof process !== "undefined" && process.env[k]) || d;
const cdb = db.getSiblingDB(dbname);
cdb.dropDatabase();

cdb.createCollection("transport_buckets", { validator: { $jsonSchema: {
  bsonType: "object", required: ["evidence_id", "custody_id", "hour", "count", "points"],
  properties: { count: { bsonType: "int", minimum: 0, maximum: 60 },
                points: { bsonType: "array", maxItems: 60 } } } } });
cdb.transport_buckets.createIndex({ custody_id: 1, hour: 1 }, { unique: true });
cdb.transport_buckets.createIndex({ "points.loc": "2dsphere" });
cdb.transport_buckets.createIndex({ evidence_id: 1 });

cdb.createCollection("forensic_reports", { validator: { $jsonSchema: {
  bsonType: "object",
  required: ["evidence_id", "tool", "tool_version", "analyst_id", "report_sha256", "created_at", "findings"],
  properties: {
    evidence_id: { bsonType: ["int", "long"] }, custody_id: { bsonType: ["int", "long", "null"] },
    tool: { enum: ["Cellebrite", "Autopsy", "FTK", "custom"] },
    tool_version: { bsonType: "string", minLength: 1 }, analyst_id: { bsonType: ["int", "long"] },
    report_sha256: { bsonType: "string", pattern: "^[0-9a-f]{64}$" },
    created_at: { bsonType: "date" }, findings: { bsonType: "object" } } } } });
cdb.forensic_reports.createIndex({ evidence_id: 1 });

cdb.createCollection("ledger", { validationAction: "error", validator: { $jsonSchema: {
  bsonType: "object", required: ["seq", "ts", "table", "op", "pk", "row", "prev_hash", "hash"],
  properties: {
    seq: { bsonType: ["int", "long"] }, ts: { bsonType: "string" }, table: { bsonType: "string" },
    op: { enum: ["INSERT", "UPDATE"] }, pk: { bsonType: "string" }, row: { bsonType: "object" },
    prev_hash: { bsonType: "string", pattern: "^[0-9a-f]{64}$" },
    hash: { bsonType: "string", pattern: "^[0-9a-f]{64}$" } } } } });
cdb.ledger.createIndex({ seq: 1 }, { unique: true });
cdb.ledger.createIndex({ table: 1, pk: 1, seq: 1 });

cdb.createCollection("sessions");
cdb.sessions.createIndex({ expires_at: 1 }, { expireAfterSeconds: 0 });

// ---- least-privilege roles ----
function upsertRole(name, privileges) {
  if (cdb.getRole(name)) cdb.updateRole(name, { privileges, roles: [] });
  else cdb.createRole({ role: name, privileges, roles: [] });
}
upsertRole("ledgerAppender", [{ resource: { db: dbname, collection: "ledger" }, actions: ["insert", "find"] }]);
upsertRole("ledgerReader", [{ resource: { db: dbname, collection: "ledger" }, actions: ["find"] }]);
upsertRole("cocAppRole", ["transport_buckets", "forensic_reports", "sessions"].map(c => (
  { resource: { db: dbname, collection: c }, actions: ["find", "insert", "update", "remove"] })));

const admin = db.getSiblingDB("admin");
function upsertUser(user, pwd, roles) {
  if (admin.getUser(user)) admin.updateUser(user, { pwd, roles });
  else admin.createUser({ user, pwd, roles });
}
// The app user cannot touch the ledger at all; only the worker may append.
upsertUser("cocApp", env("MONGO_APP_PASSWORD", "AppDemo2026"), [{ role: "cocAppRole", db: dbname }]);
upsertUser("cocLedger", env("MONGO_LEDGER_PASSWORD", "LedgerDemo2026"), [{ role: "ledgerAppender", db: dbname }]);
upsertUser("cocLedgerAudit", env("MONGO_AUDITOR_PASSWORD", "AuditDemo2026"),
           [{ role: "ledgerReader", db: dbname }, { role: "read", db: dbname }]);
print("custodychain Mongo schema ready");
