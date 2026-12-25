"""
A building is a list of flat faces, whatever file it came from. The walkthrough draws the faces and
the site scan is measured against the same faces, so both always talk about the same building.
Everything is in metres, and z points up.
"""

from dataclasses import dataclass, field

import mapbox_earcut
import numpy as np
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.geometry.polygon import orient

UP = np.array([0.0, 0.0, 1.0])
# What a scan is measured against. Furniture, frames and glass are only for show.
STRUCTURE = {"wall", "column", "floor", "ceiling", "reveal", "stair", "beam"}


@dataclass
class Face:
    kind: str
    material: str
    storey: int
    origin: np.ndarray
    u: np.ndarray
    v: np.ndarray
    polygon: Polygon
    element: str = ""
    room: str = ""
    colour: tuple | None = None
    extra: dict = field(default_factory=dict)

    @property
    def normal(self):
        return np.cross(self.u, self.v)

    def to_world(self, points):
        points = np.asarray(points, dtype=float)
        return self.origin + points[:, :1] * self.u + points[:, 1:2] * self.v

    def to_flat(self, points):
        offset = np.asarray(points, dtype=float) - self.origin
        return np.stack([offset @ self.u, offset @ self.v], axis=1)

    def distance(self, points):
        return (np.asarray(points, dtype=float) - self.origin) @ self.normal

    @property
    def middle(self):
        return self.to_world(np.array(self.polygon.representative_point().coords))[0]


def polygons_of(shape):
    """Every polygon in a shapely answer, which may be empty or mixed."""
    if shape.is_empty:
        return []
    if isinstance(shape, Polygon):
        return [shape]
    return [part for part in getattr(shape, "geoms", []) if isinstance(part, (Polygon, MultiPolygon))
            for part in polygons_of(part)]  # fmt: skip


def triangulate(polygon):
    """Points and triangles of a flat polygon with holes, turning the same way as the polygon."""
    polygon = orient(polygon)
    rings = [np.array(ring.coords)[:-1, :2] for ring in (polygon.exterior, *polygon.interiors)]
    points = np.concatenate(rings)
    ends = np.cumsum([len(ring) for ring in rings]).astype(np.uint32)
    triangles = mapbox_earcut.triangulate_float64(points, ends).reshape(-1, 3).astype(np.int64)
    if len(triangles):
        a, b, c = (points[triangles[:, index]] for index in range(3))
        turn = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
        triangles[turn < 0] = triangles[turn < 0][:, ::-1]
        triangles = triangles[np.abs(turn) > 1e-10]
    return points, triangles


def wall_face(start, end, bottom, top, **about):
    """An upright face from start to end. It looks to the right of that direction."""
    start, end = np.asarray(start, dtype=float), np.asarray(end, dtype=float)
    length = float(np.hypot(*(end - start)))
    along = np.array([*(end - start) / length, 0.0])
    return Face(
        origin=np.array([*start, bottom]), u=along, v=UP,
        polygon=box(0, 0, length, top - bottom), **about,
    )  # fmt: skip


def flat_faces(shape, height, looks_up=True, **about):
    """Level faces, such as floors that look up and ceilings that look down."""
    faces = []
    for polygon in polygons_of(shape):
        if polygon.area < 1e-4:
            continue
        if looks_up:
            u, v = np.array([1.0, 0, 0]), np.array([0, 1.0, 0])
        else:
            u, v = np.array([0, 1.0, 0]), np.array([1.0, 0, 0])
            polygon = Polygon(
                [(y, x) for x, y in polygon.exterior.coords],
                [[(y, x) for x, y in ring.coords] for ring in polygon.interiors],
            )
        faces.append(Face(origin=np.array([0, 0, height]), u=u, v=v, polygon=polygon, **about))
    return faces


def box_faces(centre, size, turn=0.0, **about):
    """The six sides of a box. `centre` is the middle of its underside and `turn` is in radians."""
    x, y, z = centre
    width, depth, height = size
    along = np.array([np.cos(turn), np.sin(turn)])
    across = np.array([-along[1], along[0]])
    middle = np.array([x, y])
    corners = [
        middle + along * width / 2 * side + across * depth / 2 * end
        for side, end in ((-1, -1), (1, -1), (1, 1), (-1, 1))
    ]
    faces = [
        wall_face(corners[index], corners[(index + 1) % 4], z, z + height, **about)
        for index in range(4)
    ]
    outline = Polygon(corners)
    faces += flat_faces(outline, z + height, True, **about)
    faces += flat_faces(outline, z, False, **about)
    return faces


def ring_edges(ring, least=1e-3):
    """The straight edges of a ring, with points in the middle of a straight line left out."""
    points = np.array(ring.coords)[:-1, :2]
    count = len(points)
    keep = []
    for index in range(count):
        before, here, after = points[index - 1], points[index], points[(index + 1) % count]
        first, second = here - before, after - here
        turn = abs(first[0] * second[1] - first[1] * second[0])
        if turn > 1e-3 * max(1e-9, np.hypot(*first) * np.hypot(*second)):
            keep.append(here)
    return [
        (keep[index], keep[(index + 1) % len(keep)])
        for index in range(len(keep))
        if np.hypot(*(keep[(index + 1) % len(keep)] - keep[index])) > least
    ]
