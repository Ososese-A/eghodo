"""The four things every collection needs. Each one asks whose item it is."""

import uuid

from pymongo import ReturnDocument

from app.extensions import mongo
from app.utils.time_action import utcnow


class Table:
    def __init__(self, name):
        self.name = name

    @property
    def items(self):
        return mongo.db[self.name]

    def add(self, owner, **fields):
        item = {"_id": uuid.uuid4().hex, "owner": owner, "created_at": utcnow(), **fields}
        self.items.insert_one(item)
        return item

    def find(self, owner, item_id):
        return self.items.find_one({"_id": item_id, "owner": owner})

    def list(self, owner, sort=(("created_at", -1),), **where):
        return list(self.items.find({"owner": owner, **where}).sort(list(sort)))

    def change(self, owner, item_id, where=None, **fields):
        """Returns the changed item, or None when it is not there or no longer fits `where`."""
        return self.items.find_one_and_update(
            {"_id": item_id, "owner": owner, **(where or {})},
            {"$set": fields}, return_document=ReturnDocument.AFTER,
        )  # fmt: skip
