"""Links for contractors. Whoever has the link sees the snags given to that contractor."""

import secrets

from app.extensions import mongo
from app.models.table import Table

links = Table("links")


def create_indexes():
    mongo.db.links.create_index("token", unique=True)


def make(owner, house_id, assignee):
    found = mongo.db.links.find_one({"owner": owner, "house": house_id, "assignee": assignee, "open": True})
    return found or links.add(owner, house=house_id, assignee=assignee, token=secrets.token_urlsafe(16), open=True)


def find_open(token):
    return mongo.db.links.find_one({"token": token, "open": True})
