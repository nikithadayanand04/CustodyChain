"""GPS pings into time buckets (MongoDB bucket pattern)."""
import datetime as dt

from pymongo.errors import DuplicateKeyError

from . import db

MAX_POINTS = 60


class BucketFull(Exception):
    pass


def record_ping(custody_id, evidence_id, vehicle, lat, lng, ts=None, seal_intact=True, mongo_db=None):
    """One document per (custody_id, hour): $push the point, $inc the count, cap at 60 points."""
    ts = ts or dt.datetime.now(dt.timezone.utc)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=dt.timezone.utc)
    hour = ts.replace(minute=0, second=0, microsecond=0)
    point = {"t": ts, "loc": {"type": "Point", "coordinates": [float(lng), float(lat)]}, "seal_intact": bool(seal_intact)}
    coll = (mongo_db if mongo_db is not None else db.mongo("app")).transport_buckets
    try:
        coll.update_one(
            {"custody_id": int(custody_id), "hour": hour, "count": {"$lt": MAX_POINTS}},
            {"$push": {"points": point}, "$inc": {"count": 1},
             "$setOnInsert": {"evidence_id": int(evidence_id), "vehicle": vehicle},
             "$max": {"seal_broken": not seal_intact}},
            upsert=True)
    except DuplicateKeyError:
        raise BucketFull("This hour's bucket is full (max 60 pings per hour).") from None
