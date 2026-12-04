"""Central configuration, read from .env / environment variables."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env(name, default=None):
    return os.environ.get(name, default)


MYSQL_HOST = env("MYSQL_HOST", "127.0.0.1")
MYSQL_PORT = int(env("MYSQL_PORT", "3307"))
MYSQL_DB = env("MYSQL_DB", "custodychain")
MONGO_DB = env("MONGO_DB", "custodychain")
MONGO_HOSTS = env("MONGO_HOSTS", "127.0.0.1:27031,127.0.0.1:27032,127.0.0.1:27033")
MONGO_RS = env("MONGO_RS", "rs0")

# Each component connects with its own least-privilege account.
# A suffix lets the test suite run a fully separate copy (database, roles, users)
# next to the demo data: MYSQL_DB=custodychain_test + USER_SUFFIX=_test.
USER_SUFFIX = env("USER_SUFFIX", "")
MYSQL_USERS = {
    "root": ("root", env("MYSQL_ROOT_PASSWORD", "")),
    "app": ("coc_app_user" + USER_SUFFIX, env("MYSQL_APP_PASSWORD", "")),
    "worker": ("coc_worker_user" + USER_SUFFIX, env("MYSQL_WORKER_PASSWORD", "")),
    "verifier": ("coc_verifier_user" + USER_SUFFIX, env("MYSQL_VERIFIER_PASSWORD", "")),
    "auditor": ("coc_auditor_user" + USER_SUFFIX, env("MYSQL_AUDITOR_PASSWORD", "")),
    "lab": ("coc_lab_user" + USER_SUFFIX, env("MYSQL_LAB_PASSWORD", "LabDemo#2026")),
}
MONGO_USERS = {
    "root": (env("MONGO_ROOT_USER", "root"), env("MONGO_ROOT_PASSWORD", "")),
    "app": ("cocApp" + USER_SUFFIX, env("MONGO_APP_PASSWORD", "")),
    "ledger": ("cocLedger" + USER_SUFFIX, env("MONGO_LEDGER_PASSWORD", "")),
    "auditor": ("cocLedgerAudit" + USER_SUFFIX, env("MONGO_AUDITOR_PASSWORD", "")),
}

SECRET_KEY = env("FLASK_SECRET_KEY", "dev-only-secret")
ANCHORS_PATH = Path(env("ANCHORS_PATH", "anchors/anchors.jsonl"))
if not ANCHORS_PATH.is_absolute():
    ANCHORS_PATH = BASE_DIR / ANCHORS_PATH
BACKUP_DIR = Path(env("BACKUP_DIR", "backups"))
if not BACKUP_DIR.is_absolute():
    BACKUP_DIR = BASE_DIR / BACKUP_DIR
BACKUP_KEY = env("BACKUP_KEY", "")            # 64 hex chars (AES-256); scripts/migrate.py creates it
BACKUP_KEEP = int(env("BACKUP_KEEP", "14"))     # newest N backup pairs kept on disk
SCHEDULE_VERIFY = env("SCHEDULE_VERIFY", "02:00")
SCHEDULE_BACKUP = env("SCHEDULE_BACKUP", "02:30")
EVIDENCE_STORE = Path(env("EVIDENCE_STORE", "evidence_store"))
if not EVIDENCE_STORE.is_absolute():
    EVIDENCE_STORE = BASE_DIR / EVIDENCE_STORE

CATALOG_PATH = Path(env("CATALOG_PATH", "db/catalog.json"))
if not CATALOG_PATH.is_absolute():
    CATALOG_PATH = BASE_DIR / CATALOG_PATH
LAB_CASE_FIR = "LAB-0000"     # the DBMS Laboratory sandbox investigation

MAX_UPLOAD_BYTES = int(env("MAX_UPLOAD_MB", "2048")) * 1024 * 1024   # SRS: up to 2 GB per file (streamed)
ALLOWED_EXTENSIONS = {"pdf", "jpg", "jpeg", "png", "mp4", "zip", "e01", "dd", "json", "txt"}
SESSION_IDLE_MINUTES = 15
LOCKOUT_FAILURES = 5
LOCKOUT_MINUTES = 15


def mongo_uri(who="app", db=None):
    user, pwd = MONGO_USERS[who]
    from urllib.parse import quote_plus
    auth_db = "admin"
    return (f"mongodb://{quote_plus(user)}:{quote_plus(pwd)}@{MONGO_HOSTS}/"
            f"?replicaSet={MONGO_RS}&authSource={auth_db}")
