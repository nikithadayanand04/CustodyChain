"""The only rows ever written without a stored procedure: the first jurisdiction,
the administration unit and the first ADMIN officer (every procedure needs an
existing, active actor, so the very first actor has to be inserted by root)."""
import bcrypt

from . import db


def hash_password(pw: str, rounds: int = 12) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt(rounds)).decode()


def bootstrap_admin(badge="KA-ADM-001", name="Insp. Kavya Rao", password="Demo@123", rounds=12):
    cn = db.connect("root")
    try:
        cur = cn.cursor()
        cur.execute("INSERT INTO jurisdiction(state, district) VALUES ('Karnataka', 'Bengaluru Urban')")
        jid = cur.lastrowid
        cur.execute("INSERT INTO unit(jurisdiction_id, unit_name, unit_type) "
                    "VALUES (%s, 'CEN Cyber Crime Police Station, Bengaluru', 'cyber_cell')", (jid,))
        uid = cur.lastrowid
        cur.execute("INSERT INTO officer(badge_no, full_name, designation, role, unit_id, password_hash) "
                    "VALUES (%s, %s, 'Inspector (Systems)', 'ADMIN', %s, %s)",
                    (badge, name, uid, hash_password(password, rounds)))
        return {"jurisdiction_id": jid, "unit_id": uid, "admin_id": cur.lastrowid}
    finally:
        cn.close()
