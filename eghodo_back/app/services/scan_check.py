"""
Compares the scan with the drawing and lists what was built differently.

Every number comes from measuring. For each wall, floor and ceiling the scan points in front of it
are collected, and their middle distance says how far it is from where it should be. The tilt and
the bumps follow from the same points. Openings are measured on all four sides.
"""

from dataclasses import dataclass, field, replace

import numpy as np
import open3d
import shapely
from shapely.geometry import LineString, MultiPoint, Point, Polygon, box

from app.readers.Reader_base import shape
from app.services import scan_fit
from app.utils.face_action import polygons_of, triangulate

REACH = 0.12
BLOCK = 0.5
LEAST_POINTS = 40
MOST_SHOWN = 350_000


@dataclass
class Defect:
    kind: str
    what: str
    text: str
    mm: float | None
    severity: str
    storey: int
    place: np.ndarray
    room: str = ""
    element: str = ""
    size: float = 0.0
    extra: dict = field(default_factory=dict)

    def record(self):
        return {
            "kind": self.kind, "what": self.what, "text": self.text,
            "mm": None if self.mm is None else round(float(self.mm)), "severity": self.severity,
            "storey": self.storey, "room": self.room, "element": self.element,
            "place": [round(float(value), 3) for value in self.place],
        }  # fmt: skip


def check(points, faces, plan, matrix, tolerance_mm=10):
    """Returns the defects, a summary, and the points for the heatmap."""
    storeys, limit = plan["storeys"], tolerance_mm / 1000
    points = points @ matrix[:3, :3].T + matrix[:3, 3]
    cloud = scan_fit.cloud_of(points)
    cloud.estimate_normals(open3d.geometry.KDTreeSearchParamHybrid(radius=0.09, max_nn=24))
    normals = np.asarray(cloud.normals)
    finder = Finder(points)

    # NOTE: STEP 1 - Measure every surface
    solids = [shape(storey["walls"]).buffer(-0.01) for storey in storeys]
    surfaces = split_by_room(faces, storeys)
    results = []
    for face in surfaces:
        result = measure(face, points, normals, finder, storeys, solids)
        if result:
            results.append(result)

    # NOTE: STEP 2 - Turn what is over the limit into defects
    defects = [
        *surface_defects(results, storeys, limit),
        *missing_walls(results, points, normals, finder, storeys),
        *opening_defects(points, normals, finder, storeys, limit),
    ]
    gaps = surface_distance(points, faces)
    defects += extra_objects(points, gaps, storeys)
    defects.sort(key=lambda defect: (["critical", "major", "minor"].index(defect.severity), -abs(defect.mm or 1e6)))

    # NOTE: STEP 3 - Say how much was seen, because what was not scanned was not checked
    area = sum(result["area"] for result in results)
    seen = sum(result["area"] * result["seen"] for result in results)
    unseen = {}
    for result in results:
        face = result["face"]
        if result["seen"] < 0.3 and face.room and result["area"] > 1:
            unseen.setdefault(face.room, 0)
            unseen[face.room] += 1
    summary = {
        "scanned": round(seen / area, 3) if area else 0, "surfaces": len(results),
        "tolerance_mm": tolerance_mm, "not_scanned": unseen,
        "within": round(float((gaps < limit).mean()), 3),
    }  # fmt: skip
    return defects, summary, heatmap(points, gaps)


class Finder:
    """Finds the points near a surface without looking at all of them."""

    def __init__(self, points):
        cells = np.floor(points / BLOCK).astype(np.int64)
        self.low = cells.min(0)
        cells -= self.low
        self.size = cells.max(0) + 1
        keys = (cells[:, 0] * self.size[1] + cells[:, 1]) * self.size[2] + cells[:, 2]
        self.order = np.argsort(keys, kind="stable")
        self.keys = keys[self.order]

    def near(self, low, high):
        first = np.clip(np.floor(np.asarray(low) / BLOCK).astype(int) - self.low, 0, self.size - 1)
        last = np.clip(np.floor(np.asarray(high) / BLOCK).astype(int) - self.low, 0, self.size - 1)
        columns, rows = np.meshgrid(np.arange(first[0], last[0] + 1), np.arange(first[1], last[1] + 1))
        base = (columns.ravel() * self.size[1] + rows.ravel()) * self.size[2]
        starts = np.searchsorted(self.keys, base + first[2], "left")
        ends = np.searchsorted(self.keys, base + last[2], "right")
        parts = [self.order[a:b] for a, b in zip(starts, ends, strict=True) if b > a]
        return np.concatenate(parts) if parts else np.empty(0, dtype=int)


def split_by_room(faces, storeys):
    """One long wall or slab passes several rooms. Each room gets its own part, so that a problem
    in one room is not hidden by good work in the next."""
    parts = []
    rooms = [[(room, shape(room["polygon"])) for room in storey["rooms"]] for storey in storeys]
    for face in faces:
        if face.kind not in {"wall", "column", "floor", "ceiling"} or in_opening(face, storeys):
            continue
        pieces = []
        for room, polygon in rooms[face.storey]:
            if face.kind in {"floor", "ceiling"}:
                corners = [face.to_flat(np.column_stack([ring.coords, np.zeros(len(ring.coords))]))
                           for part in polygons_of(polygon) for ring in (part.exterior, *part.interiors)]  # fmt: skip
                pieces.append((room["id"], face.polygon.intersection(Polygon(corners[0], corners[1:]).buffer(0))))
                continue
            x1, y1, x2, y2 = face.polygon.bounds
            for side in (0.12, -0.45):
                # Where the room lies in front of the wall, or behind it when this is the outside.
                line = face.to_world([[x1, 0], [x2, 0]]) + face.normal * side
                met = LineString(line[:, :2]).intersection(polygon)
                if met.length < 0.3:
                    continue
                ends = np.array([point for part in shapely.get_parts(met) for point in part.coords])
                spans = face.to_flat(np.column_stack([ends, np.zeros(len(ends))]))[:, 0]
                owner = room["id"] if side > 0 else ""
                pieces.append((owner, face.polygon.intersection(box(spans.min(), y1, spans.max(), y2))))
                break
        if not any(owner for owner, _ in pieces) and face.kind in {"floor", "ceiling"}:
            pieces = [(face.room, face.polygon)]
        for owner, polygon in pieces or [(face.room, face.polygon)]:
            parts += [replace(face, room=owner, polygon=part) for part in polygons_of(polygon)]
    return parts


def in_opening(face, storeys):
    """The thin sides of a door or window gap. They are measured with the opening itself."""
    x1, y1, x2, y2 = face.polygon.bounds
    if face.kind != "wall" or x2 - x1 > 0.5:
        return False
    line = LineString(face.to_world([[x1, 0], [x2, 0]])[:, :2])
    return any(Polygon(opening["shape"]).buffer(0.02).contains(line) for opening in storeys[face.storey]["openings"])


def measure(face, points, normals, finder, storeys, solids):
    """How far one surface is from the drawing, how it leans and how much of it was scanned."""
    inner = face.polygon.buffer(-0.04)
    if inner.is_empty or inner.area < 0.05:
        return None
    corners = face.to_world(np.array(face.polygon.exterior.coords))
    near = finder.near(corners.min(0) - REACH, corners.max(0) + REACH)
    away = face.distance(points[near])
    facing = np.abs(normals[near] @ face.normal) > 0.85
    near, away = near[facing & (np.abs(away) < REACH)], away[facing & (np.abs(away) < REACH)]
    flat = face.to_flat(points[near])
    inside = shapely.contains_xy(inner, flat[:, 0], flat[:, 1])
    flat, away = flat[inside], away[inside]

    # The part that can be seen: not where another wall stands against this one.
    x1, y1, x2, y2 = inner.bounds
    grid = np.stack(np.meshgrid(np.arange(x1, x2, 0.1) + 0.05, np.arange(y1, y2, 0.1) + 0.05), -1).reshape(-1, 2)
    grid = grid[shapely.contains_xy(inner, grid[:, 0], grid[:, 1])]
    front = face.to_world(grid) + face.normal * 0.03
    if len(grid) and face.kind in {"wall", "column"}:
        grid = grid[~shapely.contains_xy(solids[face.storey], front[:, 0], front[:, 1])]
    if len(grid) < 4:
        return None
    cells = {tuple(cell) for cell in np.floor((flat - [x1, y1]) / 0.1).astype(int)}
    wanted = {tuple(cell) for cell in np.floor((grid - [x1, y1]) / 0.1).astype(int)}
    result = {"face": face, "area": len(grid) * 0.01, "seen": len(cells & wanted) / len(wanted), "offset": None}
    if len(away) < LEAST_POINTS or result["seen"] < 0.12:
        return result

    # The surface is where most points are, and points on a skirting or a pipe are left out.
    middle = busiest(away)
    good = np.abs(away - middle) < 0.045
    flat, away = flat[good], away[good]
    centre = flat.mean(0)
    table = np.column_stack([np.ones(len(flat)), flat - centre])
    answer = np.linalg.lstsq(table, away, rcond=None)[0]
    for _ in range(3):
        off = np.abs(away - table @ answer)
        good = off < max(0.006, 2.5 * np.median(off))
        answer = np.linalg.lstsq(table[good], away[good], rcond=None)[0]
    left = away - table @ answer
    span = np.ptp(np.quantile(flat, [0.02, 0.98], axis=0), axis=0)
    result.update(
        offset=float(np.median(away)), lean=float(answer[2] * span[1]), skew=float(answer[1] * span[0]),
        bumps=float(np.quantile(np.abs(smooth(flat, left)), 0.95)), points=len(flat),
    )  # fmt: skip
    return result


def busiest(away):
    counts, edges = np.histogram(away, np.arange(-REACH, REACH + 0.005, 0.005))
    counts = np.convolve(counts, [1, 2, 3, 2, 1], "same")
    return edges[np.argmax(counts)] + 0.0025


def smooth(flat, values, cell=0.15):
    """The mean height of each small square, so the noise of the scanner is not called a bump."""
    spots = np.floor((flat - flat.min(0)) / cell).astype(int)
    keys = spots[:, 0] * (spots[:, 1].max() + 1) + spots[:, 1]
    _, owner, counts = np.unique(keys, return_inverse=True, return_counts=True)
    means = np.bincount(owner, values) / counts
    return means[counts >= 6] if (counts >= 6).any() else np.zeros(1)


def grade(size, limit):
    return "minor" if size <= 2 * limit else "major"


def room_name(storeys, storey, room):
    return next((r["name"] for r in storeys[storey]["rooms"] if r["id"] == room), "")


def compass(way):
    """Up on the drawing is called north, because that is how people read a drawing."""
    names = ("east", "north-east", "north", "north-west", "west", "south-west", "south", "south-east")
    return names[round(np.degrees(np.arctan2(way[1], way[0])) / 45) % 8]


def surface_defects(results, storeys, limit):
    found = []
    for result in results:
        if result["offset"] is None:
            continue
        face, offset, lean = result["face"], result["offset"], result["lean"]
        upright = face.kind in {"wall", "column"}
        about = {"storey": face.storey, "room": face.room, "element": face.element, "place": face.middle,
                 "size": result["area"], "face": face}  # fmt: skip
        if upright and abs(lean) > limit and abs(lean) > abs(offset) * 0.8:
            # Positive means that the top is further into the room than the bottom.
            found.append({**about, "what": "lean", "mm": lean, "way": face.normal * lean})
        elif abs(offset) > limit:
            found.append({**about, "what": "place", "mm": offset, "way": face.normal * offset})
        elif not upright and max(abs(lean), abs(result["skew"])) > limit * 1.5:
            slope = max(lean, result["skew"], key=abs)
            found.append({**about, "what": "slope", "mm": slope, "way": face.normal * abs(slope)})
        elif result["bumps"] > limit:
            found.append({**about, "what": "bumps", "mm": result["bumps"], "way": np.zeros(3)})
    return [describe_group(group, storeys, limit) for group in groups_of(found, limit)]


def groups_of(found, limit):
    """Both sides of one wall, or its parts beside a door, are one defect and not several."""
    groups = []
    for item in sorted(found, key=lambda entry: -entry["size"]):
        for group in groups:
            if any(same_wall(item, other, limit) for other in group):
                group.append(item)
                break
        else:
            groups.append([item])
    return groups


def same_wall(one, two, limit):
    if one["storey"] != two["storey"]:
        return False
    a, b = one["face"], two["face"]
    if a.kind != b.kind or abs(a.normal @ b.normal) < 0.99:
        return False
    if a.kind not in {"wall", "column"}:
        return one["room"] == two["room"]
    if abs(a.distance([b.middle])[0]) > 0.45:
        return False
    if one["what"] == two["what"] and np.linalg.norm(one["way"] - two["way"]) > max(limit, 0.012):
        return False
    spans = [np.sort(a.to_flat(f.to_world(np.array(f.polygon.exterior.coords)))[:, 0]) for f in (a, b)]
    return min(spans[0][-1], spans[1][-1]) - max(spans[0][0], spans[1][0]) > -1.3


def describe_group(group, storeys, limit):
    main = max(group, key=lambda item: (item["what"] == "lean", bool(item["room"]), item["size"]))
    face, storey, what = main["face"], main["storey"], main["what"]
    size = abs(main["mm"])
    mm = round(size * 1000)
    names = list(dict.fromkeys(filter(None, (room_name(storeys, storey, item["room"]) for item in group))))
    where = " and ".join(names[:2]) or "the outside"
    side = compass(-face.normal) if face.kind in {"wall", "column"} else ""
    wall = f"{side.capitalize()} wall of {where}" if names else f"Outside face of the {compass(face.normal)} wall"
    kind = "misplaced"
    if face.kind == "floor":
        text = {"place": f"Floor of {where} is {mm} mm too {'high' if main['mm'] > 0 else 'low'}",
                "slope": f"Floor of {where} slopes by {mm} mm"}.get(what, f"Floor of {where} is uneven by {mm} mm")  # fmt: skip
        kind = "misplaced" if what == "place" else "installation"
    elif face.kind == "ceiling":
        text = {"place": f"Ceiling of {where} is {mm} mm too {'low' if main['mm'] > 0 else 'high'}",
                "slope": f"Ceiling of {where} slopes by {mm} mm"}.get(what, f"Ceiling of {where} is uneven by {mm} mm")  # fmt: skip
        kind = "dimensional" if what == "place" else "installation"
    elif what == "place":
        between = f"Wall between {where}" if len(names) > 1 else wall
        text = f"{between} is {mm} mm too far {compass(main['way'])}"
    elif what == "lean":
        kind = "installation"
        text = f"{wall} leans {mm} mm {compass(main['way'])} at the top"
    else:
        kind = "installation"
        text = f"{wall} is uneven by {mm} mm"
    return Defect(kind, f"{face.kind}_{what}", text, size * 1000, grade(size, limit), storey, main["place"],
                  main["room"], main["element"], main["size"])  # fmt: skip


def missing_walls(results, points, normals, finder, storeys):
    """
    A wall that nobody scanned looks the same as a wall that was not built. The floor tells them
    apart: you can only see the floor under a wall when the wall is not there.
    """
    found = []
    for result in results:
        face = result["face"]
        if face.kind != "wall" or result["seen"] > 0.15 or result["area"] < 0.8 or not face.room:
            continue
        x1, _, x2, _ = face.polygon.bounds
        base = face.to_world([[x1, 0], [x2, 0]])
        strip = Polygon([*base[:, :2], *(base[::-1, :2] - face.normal[:2] * 0.09)]).buffer(-0.015)
        level = storeys[face.storey]["elevation"]
        low, high = [*base[:, :2].min(0) - 0.2, level - 0.05], [*base[:, :2].max(0) + 0.2, level + 0.05]
        near = finder.near(low, high)
        near = near[(np.abs(points[near][:, 2] - level) < 0.05) & (np.abs(normals[near][:, 2]) > 0.9)]
        under = points[near][shapely.contains_xy(strip, points[near][:, 0], points[near][:, 1])]
        cells = len(np.unique(np.floor(under[:, :2] / 0.05).astype(int), axis=0))
        if strip.area and cells * 0.0025 > strip.area * 0.4:
            found.append({"face": face, "what": "missing", "mm": 0, "way": np.zeros(3), "storey": face.storey,
                          "room": face.room, "element": face.element, "place": face.middle, "size": result["area"]})  # fmt: skip
    defects = []
    for group in groups_of(found, 0.01):
        main = group[0]
        names = list(dict.fromkeys(filter(None, (room_name(storeys, item["storey"], item["room"]) for item in group))))
        where = " and ".join(names[:2])
        text = f"Wall between {where} is missing" if len(names) > 1 else f"A wall of {where} is missing"
        defects.append(Defect("missing", "wall_missing", text, None, "critical", main["storey"], main["place"],
                              main["room"], main["element"], main["size"]))  # fmt: skip
    return defects


def opening_defects(points, normals, finder, storeys, limit):
    """Measure both sides, the sill and the head of every door and window."""
    defects = []
    for number, storey in enumerate(storeys):
        for opening in storey["openings"]:
            defects += check_opening(opening, number, storey, storeys, points, normals, finder, limit)
    return defects


def check_opening(opening, number, storey, storeys, points, normals, finder, limit):
    corners = np.array(opening["shape"], dtype=float)
    along = (corners[1] - corners[0]) / np.linalg.norm(corners[1] - corners[0])
    across = np.array([-along[1], along[0]])
    middle = corners.mean(0)
    width, depth = opening["width"], opening["depth"]
    low, high = storey["elevation"] + opening["sill"], storey["elevation"] + opening["head"]
    room = width / 2 + 0.2
    reach = np.abs(along) * room + np.abs(across) * (depth / 2 + 0.05)
    near = finder.near([*(middle - reach), low - 0.2], [*(middle + reach), high + 0.2])
    offset = points[near][:, :2] - middle
    x, y, z = offset @ along, offset @ across, points[near][:, 2]
    touching = Polygon(corners).buffer(0.35)
    rooms = [r for r in storey["rooms"] if touching.intersects(shape(r["polygon"]))]
    where = " and ".join(r["name"] for r in rooms[:2])
    place = np.array([*middle, (low + high) / 2])
    about = {"storey": number, "place": place, "room": rooms[0]["id"] if rooms else "", "element": opening["id"]}
    title = f"{opening['kind'].capitalize()} {'in' if len(rooms) < 2 else 'between'} {where or 'the outside wall'}"

    # A closed door or a pane sits back in the wall. Blockwork is level with the face of the wall.
    level = np.abs(normals[near][:, :2] @ across) > 0.85
    level &= (np.abs(x) < width / 2 - 0.08) & (z > low + 0.08) & (z < high - 0.08)
    title_low = f"{title[0].lower()}{title[1:]}"
    rows = max(1, round((high - low - 0.16) / 0.1))
    filled = np.zeros(rows, dtype=bool)
    for side in (-1, 1):
        flush = level & (np.abs(y - side * depth / 2) < 0.02)
        cells = np.floor(np.column_stack([x[flush], z[flush] - low - 0.08]) / 0.1).astype(int)
        cells = np.unique(cells[cells[:, 1] < rows], axis=0)
        filled |= np.bincount(cells[:, 1], minlength=rows) * 0.1 > 0.6 * (width - 0.16)
    if filled.mean() > 0.8:
        return [Defect("missing", "opening_blocked", f"{title} is blocked up", None, "critical", **about)]
    if filled[: max(2, rows // 5)].all():
        up = (np.argmin(filled) * 0.1 + 0.03) * 1000
        return [Defect("dimensional", "opening_sill", f"Sill of the {title_low} is about {round(up / 100) * 10} cm too high",
                       up, "major", **about)]  # fmt: skip

    def edge(value, spot, facing, others):
        ok = (np.abs(value - spot) < REACH) & facing & others & (np.abs(y) < depth / 2 - 0.01)
        if ok.sum() < 15:
            return None
        gap = (value - spot)[ok]
        centre = busiest(gap)
        return float(np.median(gap[np.abs(gap - centre) < 0.02]))

    sideways = np.abs(normals[near][:, :2] @ along) > 0.8
    flat = np.abs(normals[near][:, 2]) > 0.8
    upright, between = (z > low + 0.15) & (z < high - 0.15), np.abs(x) < width / 2 - 0.15

    def side_of(way):
        """The side of the gap, or where the face of the wall ends when the side was not scanned."""
        measured = edge(x, way * width / 2, sideways, upright)
        if measured is not None:
            return measured, limit
        on_face = upright & (np.abs(np.abs(y) - depth / 2) < 0.015) & (np.abs(x * way - width / 2) < REACH)
        reach = (x * way)[on_face]
        if len(reach) < 60 or reach.max() < width / 2 + 0.06:
            return None, limit
        # The scanner's lines are a little apart, so the end of a wall is less sure than its side.
        return way * float(np.quantile(reach, 0.02) - width / 2), max(limit, 0.025)

    (left, limit_left), (right, limit_right) = side_of(-1), side_of(1)
    head = edge(z, high, flat, between)
    sill = edge(z, low, flat, between) if opening["sill"] > 0.05 else None

    found = []
    if left is not None and right is not None:
        wider, moved = right - left, (left + right) / 2
        limit = max(limit_left, limit_right)
        if abs(wider) > limit:
            word = "wide" if wider > 0 else "narrow"
            text = f"{title} is {abs(wider) * 1000:.0f} mm too {word}"
            found.append(
                Defect("dimensional", "opening_width", text, abs(wider) * 1000, grade(abs(wider), limit), **about)
            )
        elif abs(moved) > limit:
            text = f"{title} is {abs(moved) * 1000:.0f} mm too far {compass(along * moved)}"
            found.append(
                Defect("misplaced", "opening_place", text, abs(moved) * 1000, grade(abs(moved), limit), **about)
            )
    for value, part in ((sill, "Sill"), (head, "Head")):
        if value is not None and abs(value) > limit:
            text = f"{part} of the {title_low} is {abs(value) * 1000:.0f} mm too {'high' if value > 0 else 'low'}"
            found.append(Defect("dimensional", f"opening_{part.lower()}", text, abs(value) * 1000,
                                grade(abs(value), limit), **about))  # fmt: skip
    return found


def surface_distance(points, faces):
    """How far each point is from the nearest surface of the model."""
    corners, triangles, count = [], [], 0
    for face in faces:
        flat, own = triangulate(face.polygon)
        corners.append(face.to_world(flat))
        triangles.append(own + count)
        count += len(flat)
    scene = open3d.t.geometry.RaycastingScene()
    scene.add_triangles(np.concatenate(corners).astype(np.float32), np.concatenate(triangles).astype(np.uint32))
    return scene.compute_distance(open3d.core.Tensor(points.astype(np.float32))).numpy()


def extra_objects(points, gaps, storeys):
    """
    Things from floor to ceiling that are not in the drawing. Lower things are left out, because on
    a building site they are mostly bags of cement and ladders.
    """
    defects = []
    for number, storey in enumerate(storeys):
        low, high = storey["elevation"], storey["elevation"] + storey["ceiling"]
        inside = (gaps > 0.07) & (points[:, 2] > low + 0.08) & (points[:, 2] < high - 0.08)
        loose = points[inside]
        rooms = [(room, shape(room["polygon"])) for room in storey["rooms"]]
        if len(loose) < LEAST_POINTS or not rooms:
            continue
        whole = shapely.union_all([polygon for _, polygon in rooms]).buffer(-0.05)
        loose = loose[shapely.contains_xy(whole, loose[:, 0], loose[:, 1])]
        if len(loose) < LEAST_POINTS:
            continue
        cloud = scan_fit.cloud_of(loose).voxel_down_sample(0.05)
        labels, spots = np.asarray(cloud.cluster_dbscan(0.16, 6)), np.asarray(cloud.points)
        for label in range(labels.max() + 1):
            part = spots[labels == label]
            if np.ptp(part[:, 2]) < 0.85 * storey["ceiling"] - 0.16 or len(part) < 60:
                continue
            size = np.ptp(part, axis=0)
            hull = MultiPoint(part[:, :2]).convex_hull
            room = min(rooms, key=lambda entry: entry[1].distance(Point(*part[:, :2].mean(0))))[0]
            place = np.array([*part[:, :2].mean(0), (low + high) / 2])
            if hull.area < 0.01 or max(size[:2]) > 8:
                continue
            text = f"A pier or wall of about {size[0] * 100:.0f} by {size[1] * 100:.0f} cm in {room['name']} is not in the drawing"
            defects.append(Defect("extra", "extra", text, None, "critical", number, place, room["id"]))
    return defects


def heatmap(points, gaps):
    """A smaller cloud for the browser: x, y, z and the distance in millimetres, as whole numbers."""
    chosen = np.arange(len(points))
    if len(points) > MOST_SHOWN:
        chosen = np.sort(np.random.default_rng(5).choice(len(points), MOST_SHOWN, replace=False))
    middle = (points.min(0) + points.max(0)) / 2
    scale = max(0.001, float(np.ptp(points, axis=0).max()) / 60000)
    packed = np.column_stack([
        np.round((points[chosen] - middle) / scale), np.minimum(np.round(gaps[chosen] * 1000), 30000),
    ]).astype("<i2")  # fmt: skip
    return packed.tobytes(), {"middle": [round(float(v), 4) for v in middle], "scale": scale, "count": len(chosen)}
