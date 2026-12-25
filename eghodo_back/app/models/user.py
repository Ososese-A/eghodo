import uuid

from pymongo.errors import DuplicateKeyError
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import mongo
from app.utils.time_action import utcnow

DUMMY_HASH = generate_password_hash("not-a-real-password")
DEFAULTS = {"ai": "offline", "phone": "", "tolerance_mm": 10}


def create_indexes():
    mongo.db.users.create_index("email", unique=True)


def create(email, password, company):
    user = {
        "_id": uuid.uuid4().hex, "email": email, "password_hash": generate_password_hash(password),
        "company": company, "version": 1, "free_scan_used": False, "created_at": utcnow(), **DEFAULTS,
    }  # fmt: skip
    try:
        mongo.db.users.insert_one(user)
    except DuplicateKeyError:
        return None
    return user


def find(user_id):
    return mongo.db.users.find_one({"_id": user_id})


def find_by_email(email):
    return mongo.db.users.find_one({"email": email}) if email else None


def with_password(email, password):
    # The hash is checked even when there is no account, so the time taken does not tell which.
    user = find_by_email(email)
    matches = check_password_hash(user["password_hash"] if user else DUMMY_HASH, password)
    return user if user and matches else None


def set_password(user_id, password):
    """A new password also ends every login that is still open."""
    mongo.db.users.update_one(
        {"_id": user_id}, {"$set": {"password_hash": generate_password_hash(password)}, "$inc": {"version": 1}}
    )


def change(user_id, **fields):
    mongo.db.users.update_one({"_id": user_id}, {"$set": fields})
    return find(user_id)


def take_free_scan(user_id):
    """True for the first scan only, even when two are sent at the same moment."""
    taken = mongo.db.users.update_one({"_id": user_id, "free_scan_used": False}, {"$set": {"free_scan_used": True}})
    return taken.modified_count == 1


def give_back_free_scan(user_id):
    mongo.db.users.update_one({"_id": user_id}, {"$set": {"free_scan_used": False}})
