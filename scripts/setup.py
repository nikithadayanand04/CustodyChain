"""Creates (or re-creates) both databases from scratch.

  python scripts/setup.py            # MySQL schema + users, Mongo replica set + users + collections
  python scripts/setup.py --mysql    # only MySQL
  python scripts/setup.py --mongo    # only MongoDB

Idempotent for MongoDB users/roles/indexes; MySQL database is dropped and rebuilt.
"""
import argparse
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import mysql.connector  # noqa: E402
from pymongo import MongoClient  # noqa: E402
from pymongo.errors import OperationFailure, ServerSelectionTimeoutError  # noqa: E402

from app import config  # noqa: E402
from db.mongo.schema import apply_mongo_schema  # noqa: E402

# Order matters: extensions before the views that read them; lab objects before the
# roles file grants on them.
SQL_FILES = ["01_schema.sql", "02_triggers.sql", "02b_extensions.sql", "03_views.sql", "04_procedures.sql",
             "06_lab.sql", "05_roles.sql"]
ROLE_RE = re.compile(r"\bcoc_(app|auditor|worker|verifier|lab)\b")
CREATE_RE = re.compile(r"^\s*CREATE\s+(TRIGGER|PROCEDURE|FUNCTION)\s+`?(\w+)`?", re.I)
DB_USERS = (("app", "coc_app"), ("worker", "coc_worker"), ("verifier", "coc_verifier"), ("auditor", "coc_auditor"),
            ("lab", "coc_lab"))


def split_sql(text):
    """Split a .sql file into statements, honouring DELIMITER lines (like the mysql client)."""
    delim, buf, out = ";", [], []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.upper().startswith("DELIMITER "):
            delim = stripped.split(None, 1)[1]
            continue
        if not buf and (stripped.startswith("--") or not stripped):
            continue
        buf.append(line)
        # a trailing "-- comment" after the delimiter does not hide the delimiter
        code = re.sub(r"\s--\s.*$", "", stripped).rstrip()
        if code.endswith(delim):
            buf[-1] = re.sub(r"\s--\s.*$", "", line).rstrip()
            stmt = "\n".join(buf).rstrip()
            stmt = stmt[: -len(delim)]
            if stmt.strip():
                out.append(stmt)
            buf = []
    if "".join(buf).strip():
        out.append("\n".join(buf))
    return out


def localize(sql):
    """Point the scripts at MYSQL_DB and suffixed roles (used by the test suite)."""
    sql = sql.replace("custodychain", config.MYSQL_DB)
    if config.USER_SUFFIX:
        sql = ROLE_RE.sub(lambda m: f"coc_{m.group(1)}{config.USER_SUFFIX}", sql)
    return sql


def mysql_root(retries=60):
    pwd = config.MYSQL_USERS["root"][1]
    last = None
    for _ in range(retries):
        for candidate in (pwd, ""):  # fresh local install has an empty root password
            try:
                cn = mysql.connector.connect(host=config.MYSQL_HOST, port=config.MYSQL_PORT, user="root",
                                             password=candidate, autocommit=True)
                if candidate != pwd:
                    cn.cursor().execute("ALTER USER 'root'@'localhost' IDENTIFIED BY %s", (pwd,))
                return cn
            except mysql.connector.Error as exc:
                last = exc
        time.sleep(1)
    raise SystemExit(f"MySQL not reachable on {config.MYSQL_HOST}:{config.MYSQL_PORT}: {last}")


def apply_sql_files(cur, names):
    """Run .sql files statement by statement. Every CREATE TRIGGER/PROCEDURE/FUNCTION is
    preceded by DROP … IF EXISTS, so the files can be re-applied to an existing database."""
    for name in names:
        text = localize((ROOT / "db" / "mysql" / name).read_text())
        for stmt in split_sql(text):
            m = CREATE_RE.match(stmt)
            try:
                if m:
                    cur.execute(f"DROP {m.group(1).upper()} IF EXISTS `{m.group(2)}`")
                cur.execute(stmt)
                if cur.with_rows:
                    cur.fetchall()
            except mysql.connector.Error as exc:
                raise SystemExit(f"{name}: {exc}\n--- statement ---\n{stmt[:600]}")
        print(f"  applied {name}")


def create_users(cur):
    sfx = config.USER_SUFFIX
    for key, role in DB_USERS:
        user, pwd = config.MYSQL_USERS[key]
        for host in ("localhost", "%"):
            cur.execute(f"DROP USER IF EXISTS '{user}'@'{host}'")
            cur.execute(f"CREATE USER '{user}'@'{host}' IDENTIFIED BY %s", (pwd,))
            cur.execute(f"GRANT {role}{sfx} TO '{user}'@'{host}'")
            cur.execute(f"SET DEFAULT ROLE {role}{sfx} TO '{user}'@'{host}'")


def export_catalog(cur):
    """Write the live schema (tables, keys, constraints, indexes, triggers, views, procedures, role
    grants) to CATALOG_PATH. The DBMS Laboratory's ER diagram and security module read this file,
    so what they show is generated from the real database, not drawn by hand."""
    db = config.MYSQL_DB
    q = lambda sql, *a: (cur.execute(sql, a), cur.fetchall())[1]  # noqa: E731
    tables = {}
    for name, comment in q("SELECT TABLE_NAME, TABLE_COMMENT FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s "
                           "AND TABLE_TYPE='BASE TABLE' ORDER BY TABLE_NAME", db):
        tables[name] = {"name": name, "columns": [], "pk": [], "unique": {}, "fks": [], "checks": [], "indexes": {},
                        "triggers": []}
    for t, col, ctype, nullable, key, extra, gen in q(
            "SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_KEY, EXTRA, GENERATION_EXPRESSION "
            "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s ORDER BY TABLE_NAME, ORDINAL_POSITION", db):
        if t in tables:
            tables[t]["columns"].append({"name": col, "type": ctype, "null": nullable == "YES", "key": key,
                                         "extra": extra, "generated": gen or None})
    for t, cname, col, ref_t, ref_c in q(
            "SELECT k.TABLE_NAME, k.CONSTRAINT_NAME, k.COLUMN_NAME, k.REFERENCED_TABLE_NAME, k.REFERENCED_COLUMN_NAME "
            "FROM information_schema.KEY_COLUMN_USAGE k WHERE k.TABLE_SCHEMA=%s ORDER BY k.TABLE_NAME, "
            "k.CONSTRAINT_NAME, k.ORDINAL_POSITION", db):
        if t not in tables:
            continue
        if cname == "PRIMARY":
            tables[t]["pk"].append(col)
        elif ref_t:
            fk = next((f for f in tables[t]["fks"] if f["name"] == cname), None)
            if not fk:
                fk = {"name": cname, "columns": [], "ref_table": ref_t, "ref_columns": []}
                tables[t]["fks"].append(fk)
            fk["columns"].append(col)
            fk["ref_columns"].append(ref_c)
        else:
            tables[t]["unique"].setdefault(cname, []).append(col)
    for t, cname, clause in q("SELECT tc.TABLE_NAME, cc.CONSTRAINT_NAME, cc.CHECK_CLAUSE FROM "
                              "information_schema.CHECK_CONSTRAINTS cc JOIN information_schema.TABLE_CONSTRAINTS tc "
                              "ON tc.CONSTRAINT_NAME = cc.CONSTRAINT_NAME AND tc.CONSTRAINT_SCHEMA = cc.CONSTRAINT_SCHEMA "
                              "WHERE cc.CONSTRAINT_SCHEMA=%s", db):
        if t in tables:
            tables[t]["checks"].append({"name": cname, "clause": clause})
    for t, iname, col, nonu in q("SELECT TABLE_NAME, INDEX_NAME, COLUMN_NAME, NON_UNIQUE FROM information_schema.STATISTICS "
                                 "WHERE TABLE_SCHEMA=%s ORDER BY TABLE_NAME, INDEX_NAME, SEQ_IN_INDEX", db):
        if t in tables:
            tables[t]["indexes"].setdefault(iname, {"columns": [], "unique": not nonu})["columns"].append(col)
    for name, timing, event, t in q("SELECT TRIGGER_NAME, ACTION_TIMING, EVENT_MANIPULATION, EVENT_OBJECT_TABLE FROM "
                                    "information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=%s ORDER BY TRIGGER_NAME", db):
        if t in tables:
            tables[t]["triggers"].append({"name": name, "timing": timing, "event": event})
    views = [r[0] for r in q("SELECT TABLE_NAME FROM information_schema.VIEWS WHERE TABLE_SCHEMA=%s ORDER BY 1", db)]
    routines = [{"name": r[0], "type": r[1], "security": r[2]} for r in
                q("SELECT ROUTINE_NAME, ROUTINE_TYPE, SECURITY_TYPE FROM information_schema.ROUTINES "
                  "WHERE ROUTINE_SCHEMA=%s ORDER BY 1", db)]
    grants = {}
    for _, role in DB_USERS:
        r = role + config.USER_SUFFIX
        rows = q(f"SHOW GRANTS FOR {r}")
        grants[role] = [row[0].replace(f"`{r}`@`%`", role).replace(db, "custodychain") for row in rows]
    import json
    config.CATALOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.CATALOG_PATH.write_text(json.dumps({"database": db, "tables": tables, "views": views,
                                               "routines": routines, "grants": grants}, indent=1, default=str))
    print(f"  schema catalog written ({len(tables)} tables, {len(views)} views, {len(routines)} routines)")


def setup_mysql():
    cn = mysql_root()
    cur = cn.cursor()
    apply_sql_files(cur, SQL_FILES)
    create_users(cur)
    export_catalog(cur)
    print(f"  MySQL database `{config.MYSQL_DB}` ready with least-privilege users")


def mongo_members():
    return [h.strip() for h in config.MONGO_HOSTS.split(",")]


def setup_mongo():
    members = mongo_members()
    first = members[0]
    root_user, root_pwd = config.MONGO_USERS["root"]
    direct = MongoClient(f"mongodb://{first}/?directConnection=true", serverSelectionTimeoutMS=3000)
    for _ in range(60):
        try:
            direct.admin.command("ping")
            break
        except ServerSelectionTimeoutError:
            time.sleep(1)
    # 1) replica set initiation (no-op when already initiated)
    try:
        direct.admin.command("replSetGetStatus")
        initiated = True
    except OperationFailure as exc:
        initiated = exc.code not in (94,)  # 94 = NotYetInitialized
        if exc.code == 13:  # Unauthorized -> already initiated and secured
            initiated = True
    if not initiated:
        cfg = {"_id": config.MONGO_RS,
               "members": [{"_id": i, "host": h, "priority": 2 if i == 0 else 1} for i, h in enumerate(members)]}
        direct.admin.command("replSetInitiate", cfg)
        print("  replica set initiated")
    # 2) wait for a primary, then create root through the localhost exception
    for _ in range(60):
        try:
            hello = direct.admin.command("hello")
            if hello.get("isWritablePrimary") or hello.get("primary"):
                break
        except OperationFailure:
            break
        time.sleep(1)
    time.sleep(1)
    primary = MongoClient(f"mongodb://{config.MONGO_HOSTS}/?replicaSet={config.MONGO_RS}",
                          serverSelectionTimeoutMS=20000)
    try:
        primary.admin.command("createUser", root_user, pwd=root_pwd, roles=["root"])
        print("  root user created (localhost exception)")
    except OperationFailure as exc:
        if exc.code not in (13, 51003, 11000):  # unauthorized / already exists
            raise
    root = MongoClient(config.mongo_uri("root"), serverSelectionTimeoutMS=20000)
    apply_mongo_schema(root, config.MONGO_DB, config.USER_SUFFIX, {
        "app": config.MONGO_USERS["app"], "ledger": config.MONGO_USERS["ledger"],
        "auditor": config.MONGO_USERS["auditor"]})
    status = root.admin.command("replSetGetStatus")
    print("  rs.status(): " + ", ".join(f"{m['name']}={m['stateStr']}(health {int(m['health'])})"
                                         for m in status["members"]))


def reset_files():
    config.EVIDENCE_STORE.mkdir(parents=True, exist_ok=True)
    config.ANCHORS_PATH.parent.mkdir(parents=True, exist_ok=True)
    for f in config.EVIDENCE_STORE.rglob("*"):
        if f.is_file() and f.name != ".gitkeep":
            f.unlink()
    config.ANCHORS_PATH.write_text("")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mysql", action="store_true")
    ap.add_argument("--mongo", action="store_true")
    args = ap.parse_args()
    both = not (args.mysql or args.mongo)
    if both or args.mysql:
        print("MySQL:")
        setup_mysql()
    if both or args.mongo:
        print("MongoDB:")
        setup_mongo()
    if both:
        reset_files()
        print("Evidence store and anchors file reset.")
        from scripts.migrate import _backup_key
        _backup_key()


if __name__ == "__main__":
    main()
