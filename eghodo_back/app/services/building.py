"""Turns a plan into the flat faces of a whole building: walls, floors, stairs, frames and roof."""

import numpy as np
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
from shapely.prepared import prep

from app.readers.Reader_base import shape
from app.utils.face_action import (
    STRUCTURE,
    Face,
    box_faces,
    flat_faces,
    polygons_of,
    ring_edges,
    wall_face,
)

ROOF_EDGE = 0.3
ROOF_THICKNESS = 0.2
STEP_HEIGHT = 0.175
BODY = 0.22


def build(plan):
    """All faces of the building, each with the room that it looks into."""
    storeys = plan["storeys"]
    if plan.get("faces"):
        faces = list(plan["faces"])
    else:
        faces = []
        for number, storey in enumerate(storeys):
            faces += storey_faces(storeys, number)
        for number, storey in enumerate(storeys):
            for opening in storey["openings"]:
                faces += fitting_faces(storey, number, opening)
    name_rooms(faces, storeys)
    return faces


def storey_faces(storeys, number):
    storey = storeys[number]
    low, top = storey["elevation"], storey["elevation"] + storey["ceiling"]
    next_floor = low + storey["floor_to_floor"]
    walls = shape(storey["walls"])
    gaps = [Polygon(opening["shape"]) for opening in storey["openings"]]
    # The walls with every opening filled in. Openings are then holes in its upright faces.
    solid = unary_union([walls, *gaps]).buffer(0.003, join_style="mitre")
    solid = solid.buffer(-0.003, join_style="mitre")
    outline = shape(storey["outline"])
    about = {"kind": "wall", "material": "wall", "storey": number}

    faces = []
    for polygon in polygons_of(solid):
        for index, ring in enumerate((polygon.exterior, *polygon.interiors)):
            outside = index == 0
            for start, end in edges_facing_out(ring, outside):
                face = wall_face(
                    start, end, low, next_floor if outside else top,
                    **{**about, "material": "outside" if outside else "wall"},
                )  # fmt: skip
                face.polygon = face.polygon.difference(holes_in(face, storey, low))
                faces += [split_face(face, piece) for piece in polygons_of(face.polygon)]
    for opening in storey["openings"]:
        faces += reveal_faces(opening, low, number)

    # NOTE: Floors and ceilings, with the stair cut out of both
    stair_up = stair_hole(storey)
    stair_down = stair_hole(storeys[number - 1]) if number else None
    doors = [
        Polygon(opening["shape"]) for opening in storey["openings"] if opening["sill"] < 0.05
    ]
    rooms = [shape(room["polygon"]) for room in storey["rooms"]]
    floor = unary_union([*[room.buffer(0.002) for room in rooms], *doors])
    for polygon in polygons_of(floor.difference(stair_down) if stair_down else floor):
        faces += flat_faces(polygon, low, kind="floor", material="floor", storey=number)
    for room in rooms:
        above = room.difference(stair_up) if stair_up else room
        faces += flat_faces(above, top, False, kind="ceiling", material="ceiling", storey=number)
    if stair_up:
        for start, end in edges_facing_out(stair_up.exterior, False):
            faces.append(wall_face(start, end, top, next_floor, kind="fitting", material="wall",
                                   storey=number))  # fmt: skip
        faces += stair_faces(storey["stair"], low, next_floor, number)

    # NOTE: What is open to the sky gets a roof
    over = shape(storeys[number + 1]["outline"]) if number + 1 < len(storeys) else None
    open_sky = outline.difference(over.buffer(0.02)) if over else outline
    for part in polygons_of(open_sky.buffer(-0.1).buffer(0.1, join_style="mitre")):
        if over:
            faces += flat_faces(part, next_floor, kind="roof", material="roof", storey=number)
            continue
        wide = part.buffer(ROOF_EDGE, join_style="mitre")
        look = {"kind": "roof", "material": "roof", "storey": number}
        faces += flat_faces(wide, next_floor + ROOF_THICKNESS, **look)
        faces += flat_faces(wide.difference(part), next_floor, False, **look)
        for start, end in edges_facing_out(wide.exterior, True):
            faces.append(wall_face(start, end, next_floor, next_floor + ROOF_THICKNESS, **look))
    return faces


def edges_facing_out(ring, outside):
    """
    A face looks to the right of its direction. Going round an outer ring against the clock, or
    round a hole with the clock, keeps the open side on the right.
    """
    edges = ring_edges(ring)
    if ring.is_ccw != outside:
        edges = [(end, start) for start, end in edges]
    return edges


def split_face(face, piece):
    return Face(face.kind, face.material, face.storey, face.origin, face.u, face.v, piece)


def holes_in(face, storey, low):
    """The openings that lie in this wall face, in the face's own coordinates."""
    holes = []
    for opening in storey["openings"]:
        corners = np.array(opening["shape"])
        for index in (0, 2):
            start, end = corners[index], corners[(index + 1) % 4]
            ends = np.array([[*start, low], [*end, low]])
            if np.abs(face.distance(ends)).max() > 0.02:
                continue
            along = sorted(face.to_flat(ends)[:, 0])
            holes.append(box(along[0], opening["sill"], along[1], opening["head"]))
    return unary_union(holes)


def reveal_faces(opening, low, number):
    """The inside edges of an opening: two sides, the head and the sill."""
    corners = np.array(opening["shape"])
    about = {"kind": "reveal", "material": "wall", "storey": number, "element": opening["id"]}
    bottom, top = low + opening["sill"], low + opening["head"]
    middle = corners.mean(0)
    faces = []
    for index in (1, 3):
        start, end = corners[index], corners[(index + 1) % 4]
        face = wall_face(start, end, bottom, top, **about)
        if face.normal[:2] @ (middle - start) < 0:
            face = wall_face(end, start, bottom, top, **about)
        faces.append(face)
    area = Polygon(corners)
    faces += flat_faces(area, top, False, **about)
    if opening["sill"] >= 0.05:
        faces += flat_faces(area, bottom, True, **about)
    return faces


def stair_hole(storey):
    return box(*storey["stair"]["box"]) if storey.get("stair") else None


def stair_faces(stair, low, top, number):
    x1, y1, x2, y2 = stair["box"]
    start, end = np.array(stair["start"]), np.array(stair["end"])
    length = float(np.hypot(*(end - start)))
    along = (end - start) / length
    across = np.array([along[1], -along[0]])
    half = (x2 - x1) / 2 if abs(along[1]) > 0.5 else (y2 - y1) / 2
    count = max(3, round((top - low) / STEP_HEIGHT))
    rise, tread = (top - low) / count, length / count
    about = {"kind": "stair", "material": "stair", "storey": number}
    faces, side = [], [(0.0, 0.0)]
    for step in range(count):
        near, far = start + along * tread * step, start + along * tread * (step + 1)
        height = low + rise * (step + 1)
        faces.append(wall_face(near - across * half, near + across * half, height - rise, height, **about))
        corners = [near - across * half, near + across * half, far + across * half, far - across * half]
        faces += flat_faces(Polygon(corners), height, **about)
        side += [(tread * step, rise * (step + 1)), (tread * (step + 1), rise * (step + 1))]
    side.append((length, 0.0))
    for sign in (1, -1):
        base = start + across * half * sign
        first, last = (base, base + along * length) if sign > 0 else (base + along * length, base)
        face = wall_face(first, last, low, top, **about)
        face.polygon = Polygon(side if sign > 0 else [(length - x, y) for x, y in side]).buffer(0)
        faces.append(face)
    back = start + along * length
    faces.append(wall_face(back + across * half, back - across * half, low, top, **about))
    return faces


def fitting_faces(storey, number, opening):
    """Frames, glass and door leaves. They are for show, and a scan is never compared with them."""
    if opening["kind"] == "opening":
        return []
    corners = np.array(opening["shape"])
    along = (corners[1] - corners[0]) / np.hypot(*(corners[1] - corners[0]))
    middle = corners.mean(0)
    turn = float(np.arctan2(along[1], along[0]))
    width, low = opening["width"], storey["elevation"]
    bottom, height = low + opening["sill"], opening["head"] - opening["sill"]
    bar = 0.05
    is_door = opening["kind"] == "door"
    look = {"kind": "fitting", "material": "door" if is_door else "frame", "storey": number,
            "element": opening["id"]}  # fmt: skip
    deep = min(0.1, opening["depth"])
    faces = []
    for side in (-1, 1):
        place = middle + along * (width - bar) / 2 * side
        faces += box_faces((*place, bottom), (bar, deep, height), turn, **look)
    faces += box_faces((*middle, bottom + height - bar), (width - 2 * bar, deep, bar), turn, **look)
    if is_door:
        if width <= 1.3:
            faces += door_leaf(storey, corners, along, middle, turn, width, bottom, height, look)
            return faces
        # A wide door is a glass sliding door.
        look = {**look, "material": "frame"}
    faces += box_faces((*middle, bottom), (width - 2 * bar, deep, bar), turn, **look)
    panes = max(1, round(width / 0.9))
    for index in range(1, panes):
        place = middle + along * (width * index / panes - width / 2)
        faces += box_faces((*place, bottom + bar), (0.04, deep * 0.6, height - 2 * bar), turn, **look)
    glass = {**look, "kind": "glass", "material": "glass"}
    half = along * (width / 2 - bar)
    faces.append(wall_face(middle - half, middle + half, bottom + bar, bottom + height - bar, **glass))
    return faces


def door_leaf(storey, corners, along, middle, turn, width, bottom, height, look):
    """The door stands open against the side with the most room."""
    across = np.array([-along[1], along[0]])
    walls = prep(shape(storey["walls"]))
    leaf_width = width - 0.1
    best = None
    for side in (1, -1):
        for end in (1, -1):
            hinge = middle + along * (width / 2 - 0.05) * end + across * 0.03 * side
            tip = hinge + across * leaf_width * side
            clear = not walls.intersects(LineString([hinge + across * 0.15 * side, tip]))
            room = next((r["area"] for r in storey["rooms"] if shape(r["polygon"]).contains(Point(tip))), 0)
            score = (clear and room > 0, room)
            if best is None or score > best[0]:
                best = score, (hinge + tip) / 2
    place = best[1]
    leaf = {**look, "material": "door"}
    return box_faces((*place, bottom + 0.01), (leaf_width, 0.04, height - 0.07), turn + np.pi / 2, **leaf)


def name_rooms(faces, storeys):
    """Say which room each face looks into, and leave it empty for the outside."""
    rooms = [
        (room["id"], storey_number, prep(shape(room["polygon"]).buffer(0.01)))
        for storey_number, storey in enumerate(storeys)
        for room in storey["rooms"]
    ]
    for face in faces:
        spot = face.middle + face.normal * 0.08
        here = Point(spot[0], spot[1])
        face.room = next(
            (room_id for room_id, storey, area in rooms if storey == face.storey and area.contains(here)),
            "",
        )


def walking_area(storey, faces, number):
    """Where a visitor can stand: the floor, less the walls, seen from hip height."""
    rooms = [shape(room["polygon"]) for room in storey["rooms"]]
    doors = [
        Polygon(opening["shape"]).buffer(0.02)
        for opening in storey["openings"]
        if opening["sill"] < 0.3 and opening["kind"] != "window"
    ]
    # An opening in a model without a door still lets people through: the walls there have no face.
    area = unary_union([*[room.buffer(0.002) for room in rooms], *doors])
    if storey.get("stair"):
        area = area.difference(stair_hole(storey))
    blocked = [
        LineString(face.to_world([[x1, 0], [x2, 0]])[:, :2]).buffer(0.01)
        for face in faces
        if face.storey == number and face.kind == "furniture" and abs(face.normal[2]) < 0.1
        for x1, _, x2, _ in [face.polygon.bounds]
        if face.origin[2] + face.polygon.bounds[1] < storey["elevation"] + 0.8
    ]
    area = area.difference(unary_union(blocked)) if blocked else area
    return area.buffer(-BODY).buffer(0.01).simplify(0.01)


def structure(faces):
    return [face for face in faces if face.kind in STRUCTURE]
