"""What every drawing reader shares: finding rooms, and one shape for the answer."""

import re

from shapely.geometry import MultiPolygon, Polygon
from shapely.ops import unary_union

from app.utils.face_action import polygons_of

ROOM_KINDS = (
    ("bath", r"bath|toilet|\bwc\b|shower|\bensuite|en-suite|wash|lavator|\bbad\b|dusch|powder"),
    ("kitchen", r"kitchen|kit\b|pantry|küche|kueche|kitch"),
    ("bed", r"bed|master|\bmbr\b|\bbr\b|guest room|schlaf|kinder|boys|girls|\bbq\b"),
    ("dining", r"dining|dine|essen"),
    ("living", r"living|sitting|lounge|parlour|parlor|family|wohn|\btv\b"),
    ("store", r"store|laundry|utility|garage|plant|storage|closet|wardrobe"),
    ("hall", r"hall|lobby|landing|corridor|passage|entrance|foyer|stair|ante|flur|galerie"),
    ("outside", r"balcony|terrace|porch|veranda|patio|car ?port"),
)
LEAST_ROOM = 0.8


class Reader_Error(Exception):
    """The file cannot be used. The message says what to do about it."""


class Reader_base:
    """A reader turns one or more files into a plan: storeys with walls, openings and rooms."""

    label = ""
    endings = ()

    def read(self, paths):
        raise NotImplementedError


def room_kind(name):
    text = (name or "").lower()
    return next((kind for kind, pattern in ROOM_KINDS if re.search(pattern, text)), "room")


def find_rooms(walls, gaps):
    """
    The rooms are the holes that are left when every door and window gap is closed.
    Returns the rooms and the outline of the whole floor.
    """
    solid = unary_union([walls, *gaps]).buffer(0.01, join_style="mitre")
    solid = solid.buffer(-0.01, join_style="mitre")
    parts = polygons_of(solid)
    outline = unary_union([Polygon(part.exterior) for part in parts])
    rooms = []
    for part in parts:
        for ring in part.interiors:
            # Walls that stand free inside a room are cut out of it again.
            room = Polygon(ring).difference(solid)
            rooms += [piece for piece in polygons_of(room) if piece.area >= LEAST_ROOM]
    return rooms, outline


def rings(shape):
    """A shape as plain lists, so it can be kept in the database."""
    return [
        [[[round(x, 4), round(y, 4)] for x, y, *_ in ring.coords]
         for ring in (polygon.exterior, *polygon.interiors)]
        for polygon in polygons_of(shape)
    ]  # fmt: skip


def shape(lists):
    return MultiPolygon([Polygon(rings_[0], rings_[1:]) for rings_ in lists]).buffer(0)


def room_record(number, storey, name, polygon):
    x1, y1, x2, y2 = (polygon.minimum_rotated_rectangle or polygon).bounds
    corners = list(polygon.minimum_rotated_rectangle.exterior.coords)
    sides = sorted(
        ((corners[index + 1][0] - corners[index][0]) ** 2
         + (corners[index + 1][1] - corners[index][1]) ** 2) ** 0.5
        for index in range(2)
    )  # fmt: skip
    return {
        "id": f"S{storey}-R{number}",
        "storey": storey,
        "name": name or f"Room {number}",
        "kind": room_kind(name),
        "area": round(polygon.area, 2),
        "length": round(sides[1], 3),
        "width": round(sides[0], 3),
        "polygon": rings(polygon),
    }
