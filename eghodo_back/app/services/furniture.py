"""
Simple furniture, so that a buyer can judge the size of a room. Each piece is a few boxes, stands
against a wall, and is only placed where it does not block a door or another piece.
"""

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from app.readers.Reader_base import shape
from app.utils.face_action import box_faces, ring_edges

FABRIC, WOOD, WHITE, DARK, METAL, LINEN, RUG = (
    (0.56, 0.52, 0.47), (0.50, 0.34, 0.21), (0.90, 0.89, 0.87), (0.16, 0.14, 0.14),
    (0.62, 0.63, 0.64), (0.88, 0.86, 0.82), (0.44, 0.22, 0.27),
)  # fmt: skip


# A piece is (width, depth, [(x, y, z, width, depth, height, colour)]). It stands with its back to
# the wall: x runs along the wall from the middle, and y runs into the room.
def bed(width=1.6):
    return width + 1.1, 2.15, [
        (0, 0.04, 0, width + 0.1, 0.08, 1.1, WOOD), (0, 1.1, 0.12, width, 2.0, 0.2, WOOD),
        (0, 1.1, 0.32, width - 0.04, 1.96, 0.22, LINEN), (0, 1.4, 0.54, width, 1.36, 0.05, FABRIC),
        (-width / 4, 0.36, 0.54, 0.6, 0.38, 0.12, WHITE), (width / 4, 0.36, 0.54, 0.6, 0.38, 0.12, WHITE),
        (-width / 2 - 0.28, 0.22, 0, 0.45, 0.4, 0.5, WOOD), (width / 2 + 0.28, 0.22, 0, 0.45, 0.4, 0.5, WOOD),
        (-width / 2 - 0.28, 0.22, 0.5, 0.16, 0.16, 0.34, LINEN), (width / 2 + 0.28, 0.22, 0.5, 0.16, 0.16, 0.34, LINEN),
    ]  # fmt: skip


def sofa(width=2.3):
    return width, 0.95, [
        (0, 0.5, 0.08, width, 0.9, 0.34, FABRIC), (0, 0.14, 0.42, width, 0.24, 0.42, FABRIC),
        (-width / 2 + 0.1, 0.5, 0.42, 0.2, 0.9, 0.2, FABRIC), (width / 2 - 0.1, 0.5, 0.42, 0.2, 0.9, 0.2, FABRIC),
        (-width / 4, 0.36, 0.42, 0.45, 0.16, 0.38, RUG), (width / 4, 0.36, 0.42, 0.45, 0.16, 0.38, LINEN),
    ]  # fmt: skip


SOFA_SET = (2.6, 2.3, [
    *sofa()[2], (0, 1.7, 0.005, 2.6, 1.6, 0.015, RUG),
    (0, 1.65, 0.3, 1.1, 0.6, 0.06, WOOD), (-0.45, 1.65, 0.02, 0.06, 0.5, 0.28, DARK),
    (0.45, 1.65, 0.02, 0.06, 0.5, 0.28, DARK),
])  # fmt: skip
TV_WALL = (1.9, 0.45, [(0, 0.22, 0.12, 1.8, 0.4, 0.36, WOOD), (0, 0.04, 0.85, 1.35, 0.05, 0.78, DARK)])
WARDROBE = (1.8, 0.62, [(0, 0.3, 0, 1.8, 0.6, 2.3, WHITE), (-0.3, 0.61, 0.9, 0.02, 0.02, 0.4, DARK),
                        (0.3, 0.61, 0.9, 0.02, 0.02, 0.4, DARK)])  # fmt: skip
WARDROBE_SMALL = (1.2, 0.62, [(0, 0.3, 0, 1.2, 0.6, 2.3, WHITE)])
DESK = (1.2, 1.0, [(0, 0.3, 0.7, 1.2, 0.55, 0.04, WOOD), (-0.56, 0.3, 0, 0.04, 0.5, 0.7, DARK),
                   (0.56, 0.3, 0, 0.04, 0.5, 0.7, DARK), (0, 0.72, 0.42, 0.44, 0.44, 0.06, FABRIC),
                   (0, 0.72, 0, 0.08, 0.08, 0.42, DARK), (0, 0.92, 0.48, 0.44, 0.05, 0.42, FABRIC)])  # fmt: skip
CHAIR = [(0, 0, 0.42, 0.42, 0.42, 0.05, FABRIC), (0, -0.19, 0.47, 0.42, 0.04, 0.42, FABRIC),
         (0, 0, 0, 0.34, 0.34, 0.42, DARK)]  # fmt: skip


def dining(seats):
    long = 0.65 * seats / 2 + 0.3
    parts = [(0, 0, 0.72, long, 0.9, 0.04, WOOD), (-long / 3, 0, 0, 0.08, 0.6, 0.72, DARK),
             (long / 3, 0, 0, 0.08, 0.6, 0.72, DARK)]  # fmt: skip
    for index in range(seats // 2):
        x = (index - (seats // 2 - 1) / 2) * 0.65
        for side in (-1, 1):
            parts += [(x + cx, side * 0.62 + (cy if side < 0 else -cy), *rest) for cx, cy, *rest in CHAIR]
    return long, 1.75, parts


def counter(width):
    parts = [(0, 0.3, 0.1, width, 0.58, 0.78, WHITE), (0, 0.3, 0.88, width, 0.62, 0.04, DARK),
             (0, 0.18, 1.45, width, 0.34, 0.7, WHITE)]  # fmt: skip
    if width > 1.7:
        parts.append((-width / 4, 0.32, 0.92, 0.55, 0.5, 0.012, METAL))
    parts.append((width / 4, 0.1, 0.92, 0.04, 0.04, 0.3, METAL))
    return width, 0.62, parts


FRIDGE = (0.72, 0.72, [(0, 0.35, 0.02, 0.7, 0.68, 1.8, METAL)])
TOILET = (0.7, 0.7, [(0, 0.1, 0.1, 0.4, 0.18, 0.8, WHITE), (0, 0.4, 0.15, 0.36, 0.5, 0.27, WHITE)])
BASIN = (0.65, 0.5, [(0, 0.23, 0.45, 0.6, 0.45, 0.4, WOOD), (0, 0.23, 0.85, 0.62, 0.46, 0.05, WHITE),
                     (0, 0.015, 1.15, 0.6, 0.02, 0.8, METAL)])  # fmt: skip
SHOWER = (0.9, 0.9, [(0, 0.45, 0, 0.9, 0.9, 0.06, WHITE), (0, 0.03, 1.0, 0.05, 0.04, 1.1, METAL)])
FLOOR_LAMP = (0.4, 0.4, [(0, 0.2, 0, 0.26, 0.26, 0.02, DARK), (0, 0.2, 0.02, 0.025, 0.025, 1.4, DARK),
                         (0, 0.2, 1.42, 0.32, 0.32, 0.26, LINEN)])  # fmt: skip
CONSOLE = (1.1, 0.36, [(0, 0.17, 0.72, 1.1, 0.32, 0.05, WOOD), (-0.5, 0.17, 0, 0.05, 0.28, 0.72, DARK),
                       (0.5, 0.17, 0, 0.05, 0.28, 0.72, DARK)])  # fmt: skip


def wish_list(kind, area):
    """What to try to place, most wanted first. Each entry is a list of sizes, largest first."""
    if kind == "living":
        return [[SOFA_SET, sofa(), sofa(1.7)], [TV_WALL], [FLOOR_LAMP]]
    if kind == "bed":
        return [[bed(1.8 if area > 18 else 1.5), bed(1.2), bed(0.9)], [WARDROBE, WARDROBE_SMALL], [DESK]]
    if kind == "kitchen":
        return [[counter(w) for w in (3.6, 3.0, 2.4, 1.8, 1.2)], [FRIDGE], [counter(w) for w in (2.4, 1.8, 1.2)]]
    if kind == "bath":
        return [[TOILET], [BASIN], [SHOWER]]
    if kind == "hall" and area > 8:
        return [[CONSOLE], [FLOOR_LAMP]]
    return []


def furnish(storeys):
    faces = []
    for number, storey in enumerate(storeys):
        for room in storey["rooms"]:
            faces += furnish_room(storey, number, room)
    return faces


def furnish_room(storey, number, room):
    polygon = shape(room["polygon"])
    polygon = max(getattr(polygon, "geoms", [polygon]), key=lambda part: part.area)
    kept = keep_clear(storey, polygon)
    faces = []

    def place(piece, corner, along, inward, low=False):
        for x, y, z, width, depth, height, colour in piece[2]:
            # Mirrors and wall cupboards do not hang in front of a window.
            if low and z >= 1:
                continue
            spot = corner + along * x + inward * y
            turn = float(np.arctan2(along[1], along[0]))
            faces.extend(
                box_faces((*spot, storey["elevation"] + z), (width, depth, height), turn,
                          kind="furniture", material="furniture", storey=number, colour=colour)
            )  # fmt: skip

    if room["kind"] == "dining":
        x, y = polygon.centroid.coords[0]
        for seats in (8, 6, 4):
            long, deep, parts = dining(seats)
            for along in (np.array([1.0, 0]), np.array([0, 1.0])):
                across = np.array([-along[1], along[0]])
                area = footprint(np.array([x, y]) - across * deep / 2, along, across, long, deep)
                if polygon.buffer(-0.45).contains(area) and not faces:
                    place((long, deep, parts), np.array([x, y]), along, across)
        return faces

    for sizes in wish_list(room["kind"], room["area"]):
        for piece in sizes:
            spot = find_spot(polygon, kept, piece, storey, room["kind"])
            if spot:
                corner, along, inward, area, hides_window = spot
                place(piece, corner, along, inward, hides_window)
                kept = unary_union([kept, area.buffer(0.04)])
                break
    return faces


def keep_clear(storey, polygon):
    """The floor in front of every door, and the stair."""
    areas = []
    for opening in storey["openings"]:
        gap = Polygon(opening["shape"])
        if opening["sill"] < 0.3 and gap.distance(polygon) < 0.05:
            areas.append(gap.buffer(0.85 if opening["kind"] == "door" else 0.7, cap_style="flat", join_style="mitre"))
    if storey.get("stair"):
        x1, y1, x2, y2 = storey["stair"]["box"]
        areas.append(Polygon([(x1, y1), (x2, y1), (x2, y2), (x1, y2)]).buffer(0.5))
    return unary_union(areas) if areas else Polygon()


def footprint(corner, along, inward, width, depth):
    left, right = corner - along * width / 2, corner + along * width / 2
    return Polygon([left, right, right + inward * depth, left + inward * depth])


def find_spot(polygon, kept, piece, storey, kind):
    """The best place along the walls. The middle of the longest free wall wins."""
    width, depth, parts = piece
    tall = max(z + height for _, _, z, _, _, height, _ in parts)
    windows = [
        Polygon(opening["shape"]) for opening in storey["openings"]
        if opening["kind"] == "window" and opening["sill"] < tall
    ]  # fmt: skip
    inner = polygon.buffer(0.01)
    best = None
    for start, end in ring_edges(polygon.exterior):
        length = float(np.hypot(*(end - start)))
        if length < width + 0.02:
            continue
        along = (end - start) / length
        inward = np.array([-along[1], along[0]])
        if not polygon.buffer(0.001).contains(Point((start + end) / 2 + inward * 0.05)):
            inward, along = -inward, -along
            start, end = end, start
        for step in np.arange(width / 2 + 0.01, length - width / 2, 0.1):
            corner = start + along * step + inward * 0.012
            area = footprint(corner, along, inward, width, depth)
            if not inner.contains(area) or area.intersects(kept):
                continue
            back = LineString([corner - along * width / 2, corner + along * width / 2]).buffer(0.35)
            hides_window = any(back.intersects(window) for window in windows)
            centred = 1 - abs(step / length - 0.5) * 2
            score = length * 0.4 + centred * (0.4 if kind == "bath" else 2.0) - 5 * hides_window
            if best is None or score > best[0]:
                best = score, (corner, along, inward, area, hides_window)
    return best[1] if best else None
