"""Encrypted backups of both databases (FR34), recorded in the append-only table backup_run.

* MySQL  — `mysqldump --single-transaction --routines --triggers --events` gives a consistent
  snapshot (one REPEATABLE READ transaction, no table locks) including every procedure,
  trigger and view.
* MongoDB — a JSON export of every collection through pymongo (`mongodump` is not installed
  here). Exported with extended JSON so ObjectIds and dates round-trip.

Each dump is gzip-compressed and encrypted with AES-256-GCM (key BACKUP_KEY in .env), then its
SHA-256 is stored in backup_run — so a backup file swapped or edited later is detectable.
Only the newest BACKUP_KEEP pairs are kept on disk; the backup_run rows stay forever.
"""
import datetime as dt
import gzip
import hashlib
import os
import subprocess
import tempfile
import time

from Crypto.Cipher import AES
from bson import json_util

from . import config, db

NONCE = 12


def _key():
    k = config.BACKUP_KEY
    if len(k) != 64:
        raise RuntimeError("BACKUP_KEY is missing from .env — run python scripts/migrate.py once to create it.")
    return bytes.fromhex(k)


def _seal(data: bytes, path):
    """gzip + AES-256-GCM: nonce ‖ ciphertext ‖ tag. Returns (sha256 of the file, size)."""
    nonce = os.urandom(NONCE)
    c = AES.new(_key(), AES.MODE_GCM, nonce=nonce)
    body, tag = c.encrypt_and_digest(gzip.compress(data, 6))
    blob = nonce + body + tag
    path.write_bytes(blob)
    return hashlib.sha256(blob).hexdigest(), len(blob)


def open_backup(path) -> bytes:
    """Decrypt + decompress a backup file (raises ValueError if it was altered)."""
    raw = path.read_bytes()
    c = AES.new(_key(), AES.MODE_GCM, nonce=raw[:NONCE])
    return gzip.decompress(c.decrypt_and_verify(raw[NONCE:-16], raw[-16:]))


def _mysqldump() -> bytes:
    user, pw = config.MYSQL_USERS["root"]
    with tempfile.NamedTemporaryFile("w", suffix=".cnf", delete=False) as f:   # password never on the command line
        q = pw.replace("\\", "\\\\").replace('"', '\\"')       # option files treat # and ; as comments unless quoted
        f.write(f'[client]\nuser={user}\npassword="{q}"\nhost={config.MYSQL_HOST}\nport={config.MYSQL_PORT}\nprotocol=TCP\n')
        cnf = f.name
    try:
        os.chmod(cnf, 0o600)
        out = subprocess.run(["mysqldump", f"--defaults-extra-file={cnf}", "--single-transaction", "--routines",
                              "--triggers", "--events", "--hex-blob", "--set-gtid-purged=OFF", "--no-tablespaces",
                              config.MYSQL_DB], capture_output=True, timeout=600)
    finally:
        os.unlink(cnf)
    if out.returncode != 0:
        raise RuntimeError("mysqldump failed: " + out.stderr.decode(errors="replace")[:240])
    return out.stdout


def _mongo_export() -> bytes:
    mdb = db.mongo("root")
    doc = {"database": config.MONGO_DB, "exported_at": dt.datetime.now(dt.timezone.utc), "collections": {}}
    for name in sorted(mdb.list_collection_names()):
        doc["collections"][name] = list(mdb[name].find({}))
    return json_util.dumps(doc).encode()


def run(actor_officer_id, kind="MANUAL"):
    """Take one backup and record it with sp_record_backup. Returns the backup_run row id + details."""
    config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%dT%H%M%S")
    t0 = time.monotonic()
    my_name, mg_name = f"mysql-{stamp}.sql.gz.enc", f"mongo-{stamp}.json.gz.enc"
    try:
        my_sha, my_size = _seal(_mysqldump(), config.BACKUP_DIR / my_name)
        mg_sha, mg_size = _seal(_mongo_export(), config.BACKUP_DIR / mg_name)
    except Exception as exc:   # record the failure too — a missing backup must be visible
        for n in (my_name, mg_name):
            (config.BACKUP_DIR / n).unlink(missing_ok=True)
        row = db.call_one("sp_record_backup", (actor_officer_id, kind, "FAILED", None, None, None, None, 0,
                                               int((time.monotonic() - t0) * 1000), str(exc)[:300]))
        return {"ok": False, "backup_id": row["backup_id"], "error": str(exc)}
    ms = int((time.monotonic() - t0) * 1000)
    row = db.call_one("sp_record_backup", (actor_officer_id, kind, "OK", my_name, my_sha, mg_name, mg_sha,
                                           my_size + mg_size, ms, "mysqldump --single-transaction + Mongo export"))
    _prune()
    return {"ok": True, "backup_id": row["backup_id"], "mysql_file": my_name, "mysql_sha256": my_sha,
            "mongo_file": mg_name, "mongo_sha256": mg_sha, "bytes": my_size + mg_size, "ms": ms}


def _prune():
    for prefix in ("mysql-", "mongo-"):
        files = sorted(config.BACKUP_DIR.glob(prefix + "*.enc"))
        for old in files[:-config.BACKUP_KEEP]:
            old.unlink(missing_ok=True)


def check(row):
    """Re-hash the files of one backup_run row: True / False / None (file pruned)."""
    out = {}
    for col in ("mysql", "mongo"):
        name, sha = row.get(f"{col}_file"), row.get(f"{col}_sha256")
        p = config.BACKUP_DIR / name if name else None
        out[col] = None if not p or not p.exists() else hashlib.sha256(p.read_bytes()).hexdigest() == sha
    return out
