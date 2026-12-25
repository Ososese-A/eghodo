"""Reads the drawings of a house, and puts in the changes that a person made when checking them."""

from app.readers.DXF_plans import DXF_plans
from app.readers.IFC_model import IFC_model
from app.readers.Reader_base import room_kind
from app.services import files
from app.utils.text_action import clean

ENDINGS = {".dxf", ".ifc"}


def paths_of(house):
    place = files.root() / "houses" / house["_id"] / "drawings"
    return [place / drawing["file"] for drawing in house["drawings"]]


def read(house):
    paths = paths_of(house)
    if paths[0].suffix == ".ifc":
        return IFC_model().read(paths)
    return DXF_plans().read(paths, [drawing["name"] for drawing in house["drawings"]])


def without_faces(plan):
    """The database keeps the plan. The faces of an IFC model are read from its file each time."""
    return {key: value for key, value in plan.items() if key != "faces"}


def ready_to_build(house):
    plan = house["plan"]
    if plan["source"] == "ifc":
        plan = {**plan, "faces": read(house)["faces"]}
    return plan


def number_in(value, low, high):
    good = isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high
    return round(float(value), 3) if good else None


def apply_changes(plan, changes):
    """
    Names, kinds and heights may change, but never the shape: that comes from the drawing.
    Returns the new plan and a list of what was not accepted.
    """
    storeys, problems = [dict(storey) for storey in plan["storeys"]], []
    asked = changes.get("storeys")
    if not isinstance(asked, list) or len(asked) != len(storeys):
        return plan, ["The floors do not match the drawing. Load the page again."]
    fixed_heights = plan["source"] == "ifc"
    level = storeys[0]["elevation"]
    for storey, change in zip(storeys, asked, strict=True):
        change = change if isinstance(change, dict) else {}
        storey["name"] = clean(change.get("name"), 60) or storey["name"]
        if not fixed_heights:
            ceiling = number_in(change.get("ceiling", storey["ceiling"]), 2, 8)
            height = number_in(change.get("floor_to_floor", storey["floor_to_floor"]), 2, 9)
            if ceiling is None or height is None or height < ceiling + 0.05:
                problems.append(f"{storey['name']}: the floor height must be at least 5 cm more than the ceiling.")
                continue
            storey.update(ceiling=ceiling, floor_to_floor=height, elevation=round(level, 3))
            level += height
        rooms = by_id(change.get("rooms"))
        storey["rooms"] = [changed_room(room, rooms.get(room["id"], {})) for room in storey["rooms"]]
        openings = by_id(change.get("openings"))
        if not fixed_heights:
            storey["openings"] = [
                changed_opening(opening, openings.get(opening["id"], {}), storey, problems)
                for opening in storey["openings"]
            ]
    return {**plan, "storeys": storeys}, problems


def by_id(items):
    return {item["id"]: item for item in items if isinstance(item, dict) and isinstance(item.get("id"), str)} \
        if isinstance(items, list) else {}  # fmt: skip


def changed_room(room, change):
    name = clean(change.get("name"), 60) or room["name"]
    return {**room, "name": name, "kind": room_kind(name) if name != room["name"] else room["kind"]}


def changed_opening(opening, change, storey, problems):
    kind = change.get("kind", opening["kind"])
    sill = number_in(change.get("sill", opening["sill"]), 0, 7)
    head = number_in(change.get("head", opening["head"]), 0.3, 8)
    if kind not in {"door", "window", "opening"} or sill is None or head is None or not (
        sill + 0.2 <= head <= storey["ceiling"]
    ):  # fmt: skip
        problems.append(f"{storey['name']}: {opening['kind']} {opening['id']} must end below the ceiling.")
        return opening
    return {**opening, "kind": kind, "sill": sill, "head": head}
