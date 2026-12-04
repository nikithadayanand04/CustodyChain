"""Nightly jobs (FR33–34), run inside the ledger worker with APScheduler:

* SCHEDULE_VERIFY (default 02:00) — whole-system verification, recorded in integrity_check
  (scope SYSTEM) through sp_record_integrity_check;
* SCHEDULE_BACKUP (default 02:30) — encrypted MySQL + MongoDB backup, recorded in backup_run.

Both act as the bot account LAB-SYS-SCHED (role AUDITOR, cannot sign in). The Admin page reads
the last runs from the database and the next runs from next_runs() — nothing is invented.
"""
import datetime as dt
import logging

from . import backup, config, db, integrity

log = logging.getLogger("scheduler")
BADGE = "LAB-SYS-SCHED"


def _actor():
    r = db.query_one("SELECT officer_id FROM v_officers WHERE badge_no = %s AND is_active = 1", (BADGE,))
    if not r:
        raise RuntimeError("Scheduler account LAB-SYS-SCHED is missing — run python scripts/migrate.py.")
    return r["officer_id"]


def verify_job():
    actor = _actor()
    report = integrity.verify(None)
    passed = sum(1 for s in report["steps"] if s["ok"])
    fails = "; ".join(f["message"] for s in report["steps"] for f in s["failures"][:1])[:480]
    row = db.call_one("sp_record_integrity_check", (actor, None, "PASS" if report["ok"] else "FAIL", passed,
                                                    len(report["steps"]), report["head"]["seq"] if report["head"] else None,
                                                    "scheduled · " + (fails or "all checks passed")))
    log.info("scheduled verification #%s: %s", row["check_id"], "PASS" if report["ok"] else "FAIL")
    return row["check_id"], report["ok"]


def backup_job():
    r = backup.run(_actor(), "SCHEDULED")
    log.info("scheduled backup #%s: %s", r["backup_id"], "OK" if r["ok"] else r.get("error"))
    return r


def _hm(s):
    h, m = s.split(":")
    return int(h), int(m)


def next_runs(now=None):
    """When each nightly job will next fire (local time)."""
    now = now or dt.datetime.now()
    out = {}
    for name, at in (("verify", config.SCHEDULE_VERIFY), ("backup", config.SCHEDULE_BACKUP)):
        h, m = _hm(at)
        t = now.replace(hour=h, minute=m, second=0, microsecond=0)
        out[name] = t if t > now else t + dt.timedelta(days=1)
    return out


def start():
    """Start the background scheduler (called by worker/ledger_worker.py)."""
    from apscheduler.schedulers.background import BackgroundScheduler
    sched = BackgroundScheduler(job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 3600})
    for job, at in ((verify_job, config.SCHEDULE_VERIFY), (backup_job, config.SCHEDULE_BACKUP)):
        h, m = _hm(at)
        sched.add_job(job, "cron", hour=h, minute=m, id=job.__name__)
    sched.start()
    log.info("scheduler started: verify at %s, backup at %s", config.SCHEDULE_VERIFY, config.SCHEDULE_BACKUP)
    return sched


def status():
    """Last runs (from the database) + next runs, for the Admin page."""
    nxt = next_runs()
    return {
        "last_verify": db.query_one("SELECT * FROM v_integrity_checks WHERE evidence_id IS NULL ORDER BY check_id DESC LIMIT 1"),
        "backups": db.query("SELECT * FROM v_backups ORDER BY backup_id DESC LIMIT 8"),
        "next_verify": nxt["verify"], "next_backup": nxt["backup"],
        "verify_at": config.SCHEDULE_VERIFY, "backup_at": config.SCHEDULE_BACKUP,
    }
