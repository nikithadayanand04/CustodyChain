"""Shared helpers for the exhibition demos (run against the seeded demo database)."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("LEDGER_GAP_GRACE", "1")

from app import config, db  # noqa: E402,F401

BOLD, DIM, RED, GREEN, AMBER, RESET = "\033[1m", "\033[2m", "\033[31m", "\033[32m", "\033[33m", "\033[0m"
if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
    BOLD = DIM = RED = GREEN = AMBER = RESET = ""


def title(text):
    print(f"\n{BOLD}{AMBER}== {text} =={RESET}")


def step(text):
    print(f"{BOLD}-> {text}{RESET}")


def ok(text):
    print(f"   {GREEN}OK{RESET}  {text}")


def bad(text):
    print(f"   {RED}XX{RESET}  {text}")


def root_conn(autocommit=True):
    user, pwd = config.MYSQL_USERS["root"]
    import mysql.connector
    return mysql.connector.connect(host=config.MYSQL_HOST, port=config.MYSQL_PORT, user=user, password=pwd,
                                   database=config.MYSQL_DB, autocommit=autocommit)


def print_verify(report, indent="   "):
    for s in report["steps"]:
        mark = f"{GREEN}PASS{RESET}" if s["ok"] else f"{RED}FAIL{RESET}"
        print(f"{indent}[{mark}] {s['name']} — {s['detail']}")
        for f in s["failures"][:3]:
            print(f"{indent}       {RED}{f['message']}{RESET}")
            print(f"{indent}       table={f['table']} row={f['pk']} field={f['field']} seq={f['seq']} "
                  f"expected={str(f['expected'])[:70]!s} found={str(f['found'])[:70]!s}")
    print(f"{indent}=> {GREEN + 'ALL CHECKS PASSED' if report['ok'] else RED + 'TAMPERING DETECTED'}{RESET}")


def officer_id(badge):
    return db.query_one("SELECT officer_id FROM v_officers WHERE badge_no = %s", (badge,))["officer_id"]
