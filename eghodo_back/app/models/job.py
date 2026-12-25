"""The slow work that waits for the worker. MongoDB is the queue, so nothing else must be installed."""

import uuid
from datetime import timedelta

from pymongo import ReturnDocument

from app.extensions import mongo
from app.utils.time_action import utcnow

STALE = timedelta(minutes=2)
MOST_TRIES = 2


def create_indexes():
    mongo.db.jobs.create_index([("status", 1), ("created_at", 1)])
    mongo.db.jobs.create_index("created_at", expireAfterSeconds=30 * 24 * 3600)


def add(owner, kind, target, **details):
    """The same work is never queued twice."""
    where = {"owner": owner, "kind": kind, "target": target, "status": "waiting"}
    return mongo.db.jobs.find_one_and_update(
        where,
        {"$set": {"details": details},
         "$setOnInsert": {"_id": uuid.uuid4().hex, "created_at": utcnow(), "tries": 0, "step": "Waiting"}},
        upsert=True, return_document=ReturnDocument.AFTER,
    )  # fmt: skip


def take():
    now = utcnow()
    # The worker says every few seconds that it is alive. Work of one that went quiet starts again.
    mongo.db.jobs.update_many(
        {"status": "working", "alive_at": {"$lt": now - STALE}, "tries": {"$lt": MOST_TRIES}},
        {"$set": {"status": "waiting"}},
    )
    return mongo.db.jobs.find_one_and_update(
        {"status": "waiting"},
        {"$set": {"status": "working", "alive_at": now, "step": "Starting"}, "$inc": {"tries": 1}},
        sort=[("created_at", 1)], return_document=ReturnDocument.AFTER,
    )  # fmt: skip


def lost():
    """Work that stopped twice, for example because the computer ran out of memory."""
    where = {"status": "working", "alive_at": {"$lt": utcnow() - STALE}, "tries": {"$gte": MOST_TRIES}}
    return mongo.db.jobs.find_one_and_update(where, {"$set": {"status": "failed"}})


def alive(job_id):
    mongo.db.jobs.update_one({"_id": job_id}, {"$set": {"alive_at": utcnow()}})


def step(job_id, text):
    mongo.db.jobs.update_one({"_id": job_id}, {"$set": {"step": text}})


def finish(job_id, status, error=""):
    mongo.db.jobs.update_one({"_id": job_id}, {"$set": {"status": status, "error": error, "ended_at": utcnow()}})


def step_of(target):
    job = mongo.db.jobs.find_one(
        {"target": target, "status": {"$in": ["waiting", "working"]}}, sort=[("created_at", -1)]
    )
    return job["step"] if job else ""
