"""
Reads floor plans saved as DXF, one file for each floor, lowest floor first.

Offices name their layers in many ways, so layers are recognised by common words. Doors and windows
are found from the gaps between walls, and the door or window symbol only says what a gap is. This
works however the symbol was drawn.
"""

import re
from pathlib import Path

import ezdxf
import numpy as np
from ezdxf import recover
from shapely.affinity import scale as scale_shape
from shapely.geometry import LineString, MultiPoint, Point, Polygon, box
from shapely.ops import polygonize, unary_union
from shapely.strtree import STRtree

from app.readers.Reader_base import (
    Reader_base,
    Reader_Error,
    find_rooms,
    rings,
    room_kind,
    room_record,
    shape,
)
from app.utils.face_action import polygons_of

LAYERS = (
    # Revit writes the numbers of doors and windows on layers such as A-DOOR-IDEN, and room names on A-AREA-IDEN.
    ("skip", r"(?<!area)-iden|dim|hatch|grid|axis|text.?note|notes?$|title|furn|elec|e-board|plumb|cota|defpoints"),
    ("window", r"win|glaz|wdw|fenster|fenetre|ventana"),
    ("door", r"door|dr\b|\bdor|tuer|tür|porte|puerta"),
    ("stair", r"stair|strs|step|treppe|escal"),
    ("column", r"column|\bcols?\b|pillar|stütze"),
    ("wall", r"wall|\bwl\b|wand|mur\b|muro|partition|brick|block.?work"),
    ("name", r"room|area|space|name|text|label|anno|raum"),
)
# What the title of a sheet says when the sheet shows something else than one floor.
OTHER_SHEETS = (
    (r"(?!.*plan).*\b(cross |long )?section\b.*", "a section, which shows the house cut open from the side"),
    (r"(?!.*plan).*\belevations?\b.*", "an elevation, which shows the house from outside"),
    (r".*\bsite (plan|layout)\b.*", "a site plan, which shows the plot"),
    (r".*\broof\b.*\b(plan|layout)\b.*", "a roof plan, which shows the house from above"),
    (r".*\bceiling (plan|layout)\b.*", "a ceiling plan"),
)
WANTED = "Send the floor plan of each floor, such as the ground floor plan and the first floor plan."
UNIT_METRES = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0}
WALL_THICKNESS = (0.05, 0.6)
WIDEST_OPENING = 6.0
HEIGHTS = {"door": (0.0, 2.1), "window": (0.9, 2.1), "opening": (0.0, 2.4)}
STOREY_NAMES = ("Ground floor", "First floor", "Second floor", "Third floor", "Fourth floor")


def layer_kind(name):
    return next((kind for kind, pattern in LAYERS if re.search(pattern, name.lower())), None)


class DXF_plans(Reader_base):
    label = "DXF floor plans"
    endings = (".dxf",)

    def __init__(self, floor_to_floor=3.15, ceiling=3.0):
        self.floor_to_floor = floor_to_floor
        self.ceiling = ceiling

    def read(self, paths, names=None):
        """`names` are what the person calls the files. On disk they have names of our own."""
        storeys, problems, refused = [], [], []
        for number, path in enumerate(paths):
            try:
                storey, notes = self.read_storey(path, number)
            except Reader_Error as error:
                own = Path(path).name
                refused.append(str(error).replace(own, names[number] if names else own))
                continue
            storeys.append(storey)
            problems += [f"{storey['name']}: {note}" for note in notes]
        if refused:
            # Every wrong file at once, so nobody has to send them again one by one.
            wanted = f" {WANTED}" if any(WANTED in message for message in refused) else ""
            raise Reader_Error(" ".join(message.replace(f" {WANTED}", "") for message in refused) + wanted)
        line_up(storeys)
        return {"source": "dxf", "storeys": storeys, "problems": problems}

    def read_storey(self, path, number):
        drawn = read_shapes(path)
        notes = []
        if not drawn["wall"] and not drawn["wall_line"]:
            found = ", ".join(sorted(drawn["layers"])[:12]) or "none"
            raise Reader_Error(
                f"No walls were found in {Path(path).name}. Put the walls on a layer with "
                f"'wall' in its name. The layers in this file are: {found}."
            )
        walls = wall_shape(drawn)
        if walls.is_empty:
            raise Reader_Error(
                f"The wall lines in {Path(path).name} do not close. Draw both sides of every "
                "wall, and close the ends at doors and windows."
            )
        walls, openings = find_openings(walls, drawn)
        rooms, outline = find_rooms(walls, [opening["shape"] for opening in openings])
        if not rooms:
            raise Reader_Error(
                f"No closed rooms were found in {Path(path).name}. Check that the outside walls make a closed outline."
            )
        records = []
        for polygon in sorted(rooms, key=lambda room: (-round(room.centroid.y), room.centroid.x)):
            record = room_record(len(records) + 1, number, name_inside(polygon, drawn["name"]), polygon)
            records.append(record)
        unnamed = sum(record["name"].startswith("Room ") for record in records)
        if unnamed:
            notes.append(f"{unnamed} rooms have no name in the drawing. Name them below.")
        for index, opening in enumerate(openings, 1):
            opening["id"] = f"S{number}-O{index}"
            opening["shape"] = rings(opening["shape"])[0][0][:4]
        name = STOREY_NAMES[number] if number < len(STOREY_NAMES) else f"Floor {number}"
        return {
            "name": name,
            "elevation": round(number * self.floor_to_floor, 3),
            "floor_to_floor": self.floor_to_floor,
            "ceiling": self.ceiling,
            "walls": rings(walls),
            "outline": rings(outline),
            "openings": openings,
            "rooms": records,
            "stair": find_stair(drawn, rooms),
        }, notes


def open_drawing(path):
    try:
        try:
            return ezdxf.readfile(path)
        except ezdxf.DXFStructureError:
            return recover.readfile(path)[0]
    except (ezdxf.DXFError, OSError, UnicodeDecodeError, ValueError) as error:
        raise Reader_Error(
            f"{Path(path).name} is not a DXF file that can be read. In AutoCAD, use Save As and "
            "choose 'AutoCAD 2018 DXF'."
        ) from error


def other_sheet(drawing):
    """What a sheet shows when it is no floor plan, or None. Only the paper around the drawing is read."""
    if not len(drawing.modelspace()):
        return "only a title page, without a drawing in it"
    titles = []
    for layout in drawing.layouts:
        if layout.name != "Model":
            titles += [" ".join(text.plain_text().split()).lower() for text in layout.query("TEXT MTEXT")]
    # Longer texts are notes, not titles.
    titles = [title for title in titles if len(title) <= 60]
    found = [(title, what) for title in titles for pattern, what in OTHER_SHEETS if re.fullmatch(pattern, title)]
    others = {title for title, _ in found}
    if any(re.search(r"\bplan\b", title) for title in titles if title not in others):
        return None
    return found[0][1] if found else None


def read_shapes(path):
    """Everything in the drawing, sorted by what its layer says it is, in metres."""
    drawing = open_drawing(path)
    other = other_sheet(drawing)
    if other:
        raise Reader_Error(f"{Path(path).name} is {other}. {WANTED}")
    drawn = {kind: [] for kind in ("wall", "wall_line", "column", "door", "window", "stair", "name")}
    drawn["layers"] = set()

    def add(entity, kind):
        if entity.dxftype() in {"TEXT", "MTEXT"}:
            text = entity.plain_text() if hasattr(entity, "plain_text") else entity.dxf.text
            middle = getattr(entity.dxf, "align_point", None) or entity.dxf.insert
            words = " ".join(text.split())
            if words:
                drawn["name"].append((float(middle[0]), float(middle[1]), words))
            return
        points, closed = outline_points(entity)
        if len(points) < 2:
            return
        if kind == "wall":
            if closed and len(points) >= 3 and Polygon(points).area > 0:
                drawn["wall"].append(Polygon(points).buffer(0))
            else:
                drawn["wall_line"].append(LineString(points))
        elif kind == "column" and len(points) >= 3:
            drawn["column"].append(Polygon(points).buffer(0))
        elif kind in {"door", "window", "stair"}:
            drawn[kind].append(LineString([*points, points[0]] if closed else points))

    def visit(entity, kind, depth=0):
        if entity.dxftype() == "INSERT" and depth < 4:
            block_kind = kind or layer_kind(entity.dxf.name)
            for part in entity.virtual_entities():
                inner = layer_kind(part.dxf.layer) if part.dxf.layer != "0" else None
                visit(part, block_kind if block_kind in {"door", "window"} else inner or block_kind,
                      depth + 1)  # fmt: skip
            for attribute in entity.attribs:
                if kind == "name":
                    add(attribute, kind)
            return
        add(entity, kind)

    for entity in drawing.modelspace():
        kind = layer_kind(entity.dxf.layer)
        drawn["layers"].add(entity.dxf.layer)
        if kind != "skip":
            visit(entity, kind)
    return to_metres(drawn, drawing.units)


def outline_points(entity):
    kind = entity.dxftype()
    if kind == "LINE":
        return [tuple(entity.dxf.start)[:2], tuple(entity.dxf.end)[:2]], False
    if kind in {"LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE"}:
        try:
            path = ezdxf.path.make_path(entity)
        except (TypeError, ValueError, ezdxf.DXFError):
            return [], False
        points = [(point.x, point.y) for point in path.flattening(0.01, segments=8)]
        return (points[:-1], True) if path.is_closed and len(points) > 3 else (points, False)
    if kind in {"SOLID", "TRACE"}:
        return [(point.x, point.y) for point in entity.wcs_vertices()], True
    return [], False


def to_metres(drawn, unit):
    shapes = [*drawn["wall"], *drawn["wall_line"]]
    if not shapes:
        return drawn
    x1, y1, x2, y2 = unary_union(shapes).bounds
    size = max(x2 - x1, y2 - y1)
    factor = UNIT_METRES.get(unit)
    # Many drawings carry the wrong unit, so a floor must also come out at a believable size.
    if not factor or not 3 <= size * factor <= 300:
        factor = next((f for f in (1.0, 0.001, 0.01, 0.0254, 0.3048) if 4 <= size * f <= 150), None)
    if not factor:
        raise Reader_Error("The size of the drawing is not clear. Set its units and save it again.")
    for kind in ("wall", "wall_line", "column", "door", "window", "stair"):
        drawn[kind] = [
            scale_shape(shape.simplify(0.002 / factor), factor, factor, origin=(0, 0)) for shape in drawn[kind]
        ]
    drawn["name"] = [(x * factor, y * factor, words) for x, y, words in drawn["name"]]
    return drawn


def thickness(polygon):
    """How thick a long thin shape is. For a room this comes out large."""
    return 2 * polygon.area / polygon.length if polygon.length else 0


def wall_shape(drawn):
    pieces = []
    lines = list(drawn["wall_line"])
    for polygon in drawn["wall"]:
        # A closed line can be the wall itself or only the edge of a room.
        if thickness(polygon) <= WALL_THICKNESS[1] / 1.2 and not is_room_edge(polygon):
            pieces.append(polygon)
        else:
            lines += [LineString(ring.coords) for ring in (polygon.exterior, *polygon.interiors)]
    if lines:
        # Extending each line by a hair closes corners that miss each other by a millimetre.
        reached = [stretch(line, 0.004) for line in lines]
        reached += [LineString(polygon.exterior.coords) for polygon in pieces]
        for face in polygonize(unary_union(reached)):
            if WALL_THICKNESS[0] / 2 < thickness(face) and not is_room_edge(face):
                pieces.append(face)
    pieces += drawn["column"]
    return unary_union(pieces).buffer(0.002, join_style="mitre").buffer(-0.002, join_style="mitre")


def is_room_edge(polygon):
    """True when a person could stand in it, so it is not a wall."""
    return not polygon.buffer(-WALL_THICKNESS[1] / 2).is_empty


def stretch(line, amount):
    points = np.array(line.coords)[:, :2]
    if len(points) < 2 or np.allclose(points[0], points[-1]):
        return line
    for end, near in ((0, 1), (-1, -2)):
        way = points[end] - points[near]
        points[end] = points[end] + way / max(np.hypot(*way), 1e-9) * amount
    return LineString(points)


def find_openings(walls, drawn):
    """Returns the walls with every opening cut out, and the openings."""
    symbols = [(shape, "door") for shape in drawn["door"]]
    symbols += [(shape, "window") for shape in drawn["window"]]
    symbols = [(shape, kind) for shape, kind in symbols if shape.length > 0.05]
    if not symbols:
        return walls, [make_opening(gap, "opening") for gap in facing_gaps(walls)]

    # NOTE: STEP 1 - A window drawn on top of an unbroken wall cuts it
    clusters = group_symbols(symbols)
    openings = []
    for cluster, kind in clusters:
        cut = crossing(walls, cluster)
        if cut is not None:
            walls = walls.difference(cut.buffer(0.001, join_style="mitre"))
            openings.append(make_opening(cut, kind))

    # NOTE: STEP 2 - Gaps that the drawing already leaves between walls
    taken = [opening["shape"] for opening in openings]
    tree = STRtree([shape for shape, _ in clusters]) if clusters else None
    gaps = {id(gap): (gap, None) for gap in facing_gaps(walls)}
    for gap in wall_end_gaps(walls):
        gaps[id(gap)] = (gap, "needs a symbol")
    found = []
    for gap, rule in gaps.values():
        if any(gap.intersection(other).area > 0.2 * gap.area for other in taken):
            continue
        kind, touch = None, 0.0
        for index in tree.query(gap.buffer(0.05)):
            shape, name = clusters[index]
            inside = shape.intersection(gap.buffer(0.03)).length
            if inside > max(touch, 0.03):
                kind, touch = name, inside
        if kind or not rule:
            found.append((gap, kind or "opening", bool(kind)))
    # A gap with a symbol wins over one without, and a small gap wins over one that reaches further.
    for gap, kind, _ in sorted(found, key=lambda item: (not item[2], item[0].area)):
        if not any(gap.intersection(other).area > 0.05 * gap.area for other in taken):
            taken.append(gap)
            openings.append(make_opening(gap, kind))
    return walls, openings


def group_symbols(symbols):
    """The lines of one door or window belong together when they touch."""
    clusters = []
    for kind in ("door", "window"):
        shapes = [symbol for symbol, name in symbols if name == kind]
        for group in polygons_of(unary_union([symbol.buffer(0.03) for symbol in shapes])):
            lines = [symbol for symbol in shapes if symbol.intersects(group)]
            clusters.append((unary_union(lines), kind))
    return clusters


def crossing(walls, cluster):
    """The part of an unbroken wall that a door or window symbol lies on."""
    hull = MultiPoint([point for line in lines_of(cluster) for point in line.coords]).convex_hull
    if hull.area < 0.01:
        return None
    covered = max(polygons_of(walls.intersection(hull)), key=lambda part: part.area, default=None)
    if covered is None or covered.area < 0.03:
        return None
    rectangle = covered.minimum_rotated_rectangle
    short, long = sorted(side_lengths(rectangle))
    if long < 0.4 or short > WALL_THICKNESS[1] or covered.area < 0.85 * rectangle.area:
        return None
    # It has to go right through the wall, not only touch it.
    beside = rectangle.buffer(0.03, join_style="mitre").difference(rectangle)
    return rectangle if walls.intersection(beside).area < 0.6 * beside.area else None


def lines_of(shape):
    return [shape] if isinstance(shape, LineString) else list(getattr(shape, "geoms", []))


def side_lengths(rectangle):
    points = np.array(rectangle.exterior.coords)
    return [float(np.hypot(*(points[index + 1] - points[index]))) for index in range(2)]


def wall_ends(walls):
    """The short edges where a wall stops, each with the direction it points to."""
    ends = []
    for polygon in polygons_of(walls):
        polygon = polygon.simplify(0.003)
        ring_list = [(ring, ring.is_ccw) for ring in (polygon.exterior, *polygon.interiors)]
        for index, (ring, ccw) in enumerate(ring_list):
            points = np.array(ring.coords)[:-1]
            solid_left = ccw if index == 0 else not ccw
            count = len(points)
            for i in range(count):
                a, b = points[i], points[(i + 1) % count]
                length = np.hypot(*(b - a))
                if not WALL_THICKNESS[0] <= length <= WALL_THICKNESS[1]:
                    continue
                way = (b - a) / length
                out = np.array([way[1], -way[0]]) * (1 if solid_left else -1)
                before, after = a - points[i - 1], points[(i + 2) % count] - b
                # Both neighbours must run back along the wall, or this is a step and not an end.
                if min(-(before @ -out), after @ -out) <= 0.02:
                    continue
                ends.append((a, b, out))
    return ends


def strip(a, b, out, reach):
    return Polygon([a, b, b + out * reach, a + out * reach])


def facing_gaps(walls):
    """Gaps between two wall ends that look straight at each other."""
    ends = wall_ends(walls)
    gaps = []
    for i, (a, b, out) in enumerate(ends):
        for c, d, other in ends[i + 1 :]:
            if out @ other > -0.999:
                continue
            across = np.array([-out[1], out[0]])
            here, there = (a + b) / 2, (c + d) / 2
            reach = (there - here) @ out
            if not 0.4 <= reach <= WIDEST_OPENING or abs((there - here) @ across) > 0.03:
                continue
            gap = strip(a, b, out, reach)
            if walls.intersection(gap.buffer(-0.02)).area < 0.005:
                gaps.append(gap)
    return gaps


def wall_end_gaps(walls):
    """Gaps between a wall end and the side of another wall, such as a door in a corner."""
    gaps = []
    for a, b, out in wall_ends(walls):
        ray = strip(a + out * 0.01, b + out * 0.01, out, WIDEST_OPENING)
        # A wall that is only touched along its side gives a line and no area, and does not close the gap.
        hits = polygons_of(walls.intersection(ray))
        if not hits:
            continue
        points = np.concatenate([np.array(part.exterior.coords) for part in hits])
        reach = float(((points - a) @ out).min())
        if reach >= 0.4:
            gaps.append(strip(a, b, out, reach))
    return gaps


def make_opening(gap, kind):
    """`shape` starts with the long side, so its first two points give the direction."""
    points = np.array(gap.minimum_rotated_rectangle.exterior.coords)[:4]
    first, second = side_lengths(Polygon(points))
    if first < second:
        points = np.roll(points, -1, axis=0)
        first, second = second, first
    sill, head = HEIGHTS[kind]
    return {
        "kind": kind,
        "shape": Polygon(points),
        "width": round(first, 3),
        "depth": round(second, 3),
        "sill": sill,
        "head": head,
    }


def name_inside(polygon, names):
    """The room's name, leaving out sizes such as 3.6 x 4.2 and areas."""
    inside = [words for x, y, words in names if polygon.contains(Point(x, y)) and re.search(r"[A-Za-zÀ-ž]{2,}", words)]
    words = [text for text in inside if not re.fullmatch(r"[\d.,x×\s]*(m²|m2|sqm|sq\.? ?m|mm|m)?", text)]
    if not words:
        return ""
    known = sorted(words, key=lambda text: (room_kind(text) == "room", len(text) > 30))
    name = re.sub(r"\s*[\d.,]+\s*(m²|m2|sqm|sq\.? ?m)\b.*$", "", known[0], flags=re.I).strip()
    return name.capitalize() if name.isupper() else name


def find_stair(drawn, rooms):
    """One straight flight. It starts at the end nearest to the word UP."""
    if not drawn["stair"]:
        return None
    x1, y1, x2, y2 = unary_union(drawn["stair"]).bounds
    if min(x2 - x1, y2 - y1) < 0.6 or max(x2 - x1, y2 - y1) < 1.5:
        return None
    area = box(x1, y1, x2, y2)
    if not any(room.intersects(area) for room in rooms):
        return None
    if y2 - y1 >= x2 - x1:
        ends = [((x1 + x2) / 2, y1), ((x1 + x2) / 2, y2)]
    else:
        ends = [(x1, (y1 + y2) / 2), (x2, (y1 + y2) / 2)]
    ups = [Point(x, y) for x, y, words in drawn["name"] if re.search(r"\bup\b", words, re.I)]
    if ups and min(up.distance(Point(ends[1])) for up in ups) < min(up.distance(Point(ends[0])) for up in ups):
        ends.reverse()
    return {"box": [round(v, 3) for v in (x1, y1, x2, y2)], "start": list(ends[0]), "end": list(ends[1])}


def line_up(storeys):
    """Put the floors on top of each other when each one was drawn somewhere else on the sheet."""
    if not storeys:
        return
    base = shape(storeys[0]["outline"]).bounds
    for number, storey in enumerate(storeys):
        bounds = shape(storey["outline"]).bounds
        far = number and not box(*bounds).intersects(box(*base))
        anchor = bounds if number == 0 or far else base
        move_storey(storey, -anchor[0], -anchor[1])


def move_storey(storey, dx, dy):
    def move(value):
        if isinstance(value[0], (int, float)):
            return [round(value[0] + dx, 4), round(value[1] + dy, 4)]
        return [move(item) for item in value]

    storey["walls"], storey["outline"] = move(storey["walls"]), move(storey["outline"])
    for opening in storey["openings"]:
        opening["shape"] = move(opening["shape"])
    for room in storey["rooms"]:
        room["polygon"] = move(room["polygon"])
    if storey["stair"]:
        x1, y1, x2, y2 = storey["stair"]["box"]
        storey["stair"] = {
            "box": [x1 + dx, y1 + dy, x2 + dx, y2 + dy],
            "start": move(storey["stair"]["start"]),
            "end": move(storey["stair"]["end"]),
        }
