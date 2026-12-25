from app.extensions import mongo
from app.models.table import Table

orders = Table("orders")


def create_indexes():
    mongo.db.orders.create_index("checkout_id")
    mongo.db.orders.create_index([("owner", 1), ("target", 1), ("status", 1)])


def is_paid(owner, target):
    return mongo.db.orders.find_one({"owner": owner, "target": target, "status": "paid"}) is not None


def mark(order_id, status):
    """Paid is final. A late message about an old checkout never undoes it."""
    changed = mongo.db.orders.update_one({"_id": order_id, "status": {"$ne": "paid"}}, {"$set": {"status": status}})
    return changed.modified_count == 1


def waiting():
    return list(mongo.db.orders.find({"status": "open"}).sort("created_at", -1).limit(50))
