"""A house type: its drawings, its plan, and the walkthrough made from them."""

import secrets

from app.extensions import mongo
from app.models.table import Table

houses = Table("houses")


def create_indexes():
    mongo.db.houses.create_index("token", unique=True, partialFilterExpression={"token": {"$type": "string"}})


def publish(owner, house_id):
    house = houses.find(owner, house_id)
    token = (house or {}).get("token") or secrets.token_urlsafe(16)
    return houses.change(owner, house_id, token=token, public=True)


def find_public(token):
    return mongo.db.houses.find_one({"token": token, "public": True})


def count_visit(house_id):
    mongo.db.houses.update_one({"_id": house_id}, {"$inc": {"visits": 1}})
