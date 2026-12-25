import gzip
from datetime import datetime
from pathlib import Path

from bson import json_util
from flask import current_app

from app.extensions import mongo
from app.models import NAMES

KEEP = 14


def create():
    """Save everything to one file, and keep the newest 14."""
    folder = Path(current_app.config["DATA_DIR"]) / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    data = {name: list(mongo.db[name].find()) for name in NAMES}
    path = folder / f"eghodo-{datetime.now():%Y%m%d-%H%M%S}.json.gz"
    part = path.with_suffix(".part")
    with gzip.open(part, "wt", encoding="utf-8") as file:
        file.write(json_util.dumps(data))
    part.replace(path)
    for old in sorted(folder.glob("eghodo-*.json.gz"))[:-KEEP]:
        old.unlink()
    return path


def restore(path):
    """Replace what is in the database with a backup. Returns how many items came back."""
    with gzip.open(path, "rt", encoding="utf-8") as file:
        data = json_util.loads(file.read())
    if not isinstance(data, dict) or set(data) != set(NAMES):
        raise ValueError("This file is not a backup of Eghodo.")
    for name, items in data.items():
        mongo.db[name].delete_many({})
        if items:
            mongo.db[name].insert_many(items)
    return {name: len(items) for name, items in data.items()}
