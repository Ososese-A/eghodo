"""Changes to a snag. Each one is written in its history, so it is always clear who did what."""

from datetime import date
from pathlib import Path

from flask import current_app
from PIL import Image, ImageOps

from app.extensions import mongo
from app.models.snag import snags
from app.readers.Reader_base import shape
from app.services import files
from app.services.words import KINDS, SEVERITIES, TRADES
from app.utils.text_action import clean
from app.utils.time_action import utcnow

STATUS = ("open", "fixed", "accepted")
SAID = {"open": "Opened again", "fixed": "Marked as fixed", "accepted": "Accepted"}
PHOTO_ENDINGS = {".jpg", ".jpeg", ".png", ".webp"}
MOST_PHOTOS = 12
LARGEST_SIDE = 1600


def show(snag):
    keys = ("text", "note", "kind", "severity", "mm", "storey", "room", "room_name", "place", "status", "assignee", "due",
            "trade", "steps", "plot", "source", "scan", "sorting")  # fmt: skip
    return {
        "id": snag["_id"], **{key: snag.get(key) for key in keys},
        "photos": [files.address(files.root() / photo) for photo in snag["photos"]],
        "history": [{**line, "at": line["at"].isoformat()} for line in snag["history"]],
        "created_at": snag["created_at"].isoformat(),
    }  # fmt: skip


def in_order(owner, **where):
    """Worst first, and the same order everywhere, so that number 4 on the page is number 4 in the PDF."""
    grade = {name: number for number, name in enumerate(SEVERITIES)}
    return sorted(
        snags.list(owner, sort=(("created_at", 1), ("_id", 1)), **where), key=lambda snag: grade[snag["severity"]]
    )


def room_at(plan, storey, place):
    from shapely.geometry import Point

    spot = Point(place[0], place[1])
    for room in plan["storeys"][storey]["rooms"]:
        if shape(room["polygon"]).buffer(0.1).contains(spot):
            return room
    return None


def read_place(plan, value, storey):
    """A spot on the plan, or None. It may come from a tap in the 3D view, which has a height too."""
    good = isinstance(value, list) and len(value) in (2, 3) and all(
        isinstance(number, (int, float)) and not isinstance(number, bool) and abs(number) < 1e5 for number in value
    )  # fmt: skip
    if not good or not isinstance(storey, int) or not plan or not 0 <= storey < len(plan["storeys"]):
        return None
    height = value[2] if len(value) == 3 else plan["storeys"][storey]["elevation"] + 1.2
    return [round(float(number), 3) for number in (value[0], value[1], height)]


def read_changes(body):
    """Returns what may change and what was wrong with the rest."""
    changes, fields = {}, {}
    for name, allowed in (("status", STATUS), ("severity", SEVERITIES), ("kind", KINDS), ("trade", TRADES)):
        if name in body:
            if body[name] in allowed:
                changes[name] = body[name]
            else:
                fields[name] = "Choose one from the list."
    if "text" in body:
        changes["text"] = clean(body["text"], 160)
        if not changes["text"]:
            fields["text"] = "Say what is wrong."
    if "assignee" in body:
        changes["assignee"] = clean(body["assignee"], 80)
    if "due" in body:
        due = clean(body["due"], 10)
        try:
            changes["due"] = date.fromisoformat(due).isoformat() if due else ""
        except ValueError:
            fields["due"] = "Choose a date."
    return changes, fields


def change(snag, changes, who, comment=""):
    changes = {key: value for key, value in changes.items() if snag.get(key) != value}
    said = []
    if "status" in changes:
        said.append(SAID[changes["status"]])
    if changes.get("assignee"):
        said.append(f"Given to {changes['assignee']}")
    if changes.get("due"):
        said.append(f"Due {changes['due']}")
    if "severity" in changes:
        said.append(f"Now {changes['severity']}")
    if "text" in changes:
        said.append("Text changed")
    if comment:
        said.append(comment)
    if not changes and not said:
        return snag
    line = {"at": utcnow(), "who": who, "text": ". ".join(said) or "Changed"}
    chosen = list(dict.fromkeys([*snag.get("chosen", []), *changes]))
    mongo.db.snags.update_one(
        {"_id": snag["_id"], "owner": snag["owner"]},
        {"$set": {**changes, "touched": True, "chosen": chosen}, "$push": {"history": line}},
    )
    return snags.find(snag["owner"], snag["_id"])


def add_photo(snag, upload, who):
    """Kept as a smaller jpg without the hidden data of the phone, such as where it was taken."""
    if len(snag["photos"]) >= MOST_PHOTOS or Path(upload.filename or "").suffix.lower() not in PHOTO_ENDINGS:
        return None
    place = files.folder("snags", snag["house"])
    path = place / f"{snag['_id']}_{len(snag['photos'])}_{utcnow():%H%M%S%f}.jpg"
    try:
        with Image.open(upload.stream) as picture:
            if picture.width * picture.height > 80_000_000:
                return None
            picture = ImageOps.exif_transpose(picture).convert("RGB")
            picture.thumbnail((LARGEST_SIDE, LARGEST_SIDE))
            picture.save(path, "JPEG", quality=84)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        current_app.logger.info("photo_not_readable")
        return None
    mongo.db.snags.update_one(
        {"_id": snag["_id"], "owner": snag["owner"]},
        {"$set": {"touched": True}, "$push": {
            "photos": path.relative_to(files.root()).as_posix(),
            "history": {"at": utcnow(), "who": who, "text": "Photo added"}}},
    )  # fmt: skip
    return snags.find(snag["owner"], snag["_id"])
