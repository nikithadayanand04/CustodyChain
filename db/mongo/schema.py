"""MongoDB collections, validators, indexes, roles and users.

Python twin of db/mongo/init.js (same definitions) so setup works without mongosh.
"""
from pymongo import ASCENDING, MongoClient
from pymongo.errors import OperationFailure

FORENSIC_REPORT_SCHEMA = {
    "$jsonSchema": {
        "bsonType": "object",
        # Only the fields common to every tool are validated; `findings` is polymorphic.
        "required": ["evidence_id", "tool", "tool_version", "analyst_id", "report_sha256", "created_at", "findings"],
        "properties": {
            "evidence_id": {"bsonType": ["int", "long"]},
            "custody_id": {"bsonType": ["int", "long", "null"]},
            "tool": {"enum": ["Cellebrite", "Autopsy", "FTK", "custom"]},
            "tool_version": {"bsonType": "string", "minLength": 1},
            "analyst_id": {"bsonType": ["int", "long"]},
            "report_sha256": {"bsonType": "string", "pattern": "^[0-9a-f]{64}$"},
            "created_at": {"bsonType": "date"},
            "findings": {"bsonType": "object"},
        },
    }
}

LEDGER_SCHEMA = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["seq", "ts", "table", "op", "pk", "row", "prev_hash", "hash"],
        "properties": {
            "seq": {"bsonType": ["int", "long"]},
            "ts": {"bsonType": "string"},
            "table": {"bsonType": "string"},
            "op": {"enum": ["INSERT", "UPDATE"]},
            "pk": {"bsonType": "string"},
            "row": {"bsonType": "object"},
            "prev_hash": {"bsonType": "string", "pattern": "^[0-9a-f]{64}$"},
            "hash": {"bsonType": "string", "pattern": "^[0-9a-f]{64}$"},
        },
    }
}

TRANSPORT_SCHEMA = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["evidence_id", "custody_id", "hour", "count", "points"],
        "properties": {
            "count": {"bsonType": "int", "minimum": 0, "maximum": 60},
            "points": {"bsonType": "array", "maxItems": 60},
        },
    }
}

# CCTV analytics output (e.g. number-plate / face detections) per exported clip. The shape of
# `detections` differs by analytics tool, so only the envelope is validated — schema-flexible
# documents are the reason this lives in MongoDB, joined to MySQL by evidence_id.
CCTV_SCHEMA = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["evidence_id", "camera_id", "source", "uploaded_by", "uploaded_at", "detections"],
        "properties": {
            "evidence_id": {"bsonType": ["int", "long"]},
            "camera_id": {"bsonType": "string", "minLength": 1, "maxLength": 60},
            "location": {"bsonType": ["string", "null"], "maxLength": 200},
            "source": {"bsonType": "string", "minLength": 1, "maxLength": 80},
            "uploaded_by": {"bsonType": ["int", "long"]},
            "uploaded_at": {"bsonType": "date"},
            "detections": {"bsonType": "array", "maxItems": 5000,
                           "items": {"bsonType": "object", "required": ["t", "label"],
                                     "properties": {"t": {"bsonType": "string"}, "label": {"bsonType": "string"},
                                                    "confidence": {"bsonType": ["double", "int", "null"],
                                                                   "minimum": 0, "maximum": 1}}}},
        },
    }
}
APP_COLLECTIONS = ("transport_buckets", "forensic_reports", "sessions", "cctv_metadata")


def ensure_cctv(db, suffix=""):
    """Create cctv_metadata (validator + indexes) if missing and grant it to the app role. Idempotent,
    so scripts/migrate.py can call it on a live database without dropping anything."""
    if "cctv_metadata" not in db.list_collection_names():
        db.create_collection("cctv_metadata", validator=CCTV_SCHEMA)
    else:
        db.command("collMod", "cctv_metadata", validator=CCTV_SCHEMA)
    db.cctv_metadata.create_index([("evidence_id", ASCENDING), ("uploaded_at", ASCENDING)])
    db.cctv_metadata.create_index([("detections.label", ASCENDING)])   # multikey index over the array
    _create_role(db, "cocAppRole" + suffix, [
        {"resource": {"db": db.name, "collection": c}, "actions": ["find", "insert", "update", "remove"]}
        for c in APP_COLLECTIONS])


def _create_role(db, name, privileges):
    try:
        db.command("createRole", name, privileges=privileges, roles=[])
    except OperationFailure as exc:
        if exc.code != 51002:  # role already exists
            raise
        db.command("updateRole", name, privileges=privileges, roles=[])


def _create_user(admin, name, pwd, roles):
    try:
        admin.command("createUser", name, pwd=pwd, roles=roles)
    except OperationFailure as exc:
        if exc.code != 51003:  # user already exists
            raise
        admin.command("updateUser", name, pwd=pwd, roles=roles)


def apply_mongo_schema(root: MongoClient, dbname: str, suffix: str, users: dict):
    root.drop_database(dbname)
    db = root[dbname]

    db.create_collection("transport_buckets", validator=TRANSPORT_SCHEMA)
    db.transport_buckets.create_index([("custody_id", ASCENDING), ("hour", ASCENDING)], unique=True)
    db.transport_buckets.create_index([("points.loc", "2dsphere")])
    db.transport_buckets.create_index([("evidence_id", ASCENDING)])

    db.create_collection("forensic_reports", validator=FORENSIC_REPORT_SCHEMA)
    db.forensic_reports.create_index([("evidence_id", ASCENDING)])

    db.create_collection("ledger", validator=LEDGER_SCHEMA, validationAction="error")
    db.ledger.create_index([("seq", ASCENDING)], unique=True)  # idempotent outbox replay
    db.ledger.create_index([("table", ASCENDING), ("pk", ASCENDING), ("seq", ASCENDING)])

    db.create_collection("sessions")
    db.sessions.create_index([("expires_at", ASCENDING)], expireAfterSeconds=0)  # TTL

    # Least-privilege custom roles
    _create_role(db, "ledgerAppender" + suffix, [
        {"resource": {"db": dbname, "collection": "ledger"}, "actions": ["insert", "find"]}])
    _create_role(db, "ledgerReader" + suffix, [
        {"resource": {"db": dbname, "collection": "ledger"}, "actions": ["find"]}])
    ensure_cctv(db, suffix)   # also creates cocAppRole over APP_COLLECTIONS

    admin = root.admin
    _create_user(admin, users["app"][0], users["app"][1], [{"role": "cocAppRole" + suffix, "db": dbname}])
    _create_user(admin, users["ledger"][0], users["ledger"][1], [{"role": "ledgerAppender" + suffix, "db": dbname}])
    _create_user(admin, users["auditor"][0], users["auditor"][1], [
        {"role": "ledgerReader" + suffix, "db": dbname},
        {"role": "read", "db": dbname}])
    print(f"  Mongo database `{dbname}`: collections, validators, indexes, roles and users ready")
