"""
Reads floor plans saved as DXF, one file for each floor, lowest floor first.

Offices name their layers in many ways, so layers are recognised by common words. Doors and windows
are found from the gaps between walls, and the door or window symbol only says what a gap is. This
works however the symbol was drawn.
"""

import re
from itertools import pairwise, permutations, product
from pathlib import Path

import ezdxf
import numpy as np
from ezdxf import recover
from shapely.affinity import scale as scale_shape
from shapely.geometry import LineString, MultiPoint, MultiPolygon, Point, Polygon, box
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
    (
        "skip",
        r"(?<!area)-iden|dim|hatch|grid|axis|text.?note|notes?$|title|furn|elec|e-board|plumb|sanr|fixt|plnt|cota|defpoints",
    ),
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
TALL_GLASS = r"curt|cwmg|curtain|storefront"
# The size in the name of a door or window, such as 900 X 2400MM or 4_2W x 3_0H.
SIZES = (
    (r"(\d)[_.](\d+) ?w ?x ?(\d)[_.](\d+) ?h", lambda n: (float(f"{n[0]}.{n[1]}"), float(f"{n[2]}.{n[3]}"))),
    (r"(?<!\d)(\d{3,4}) ?(?:mm)? ?x ?(\d{3,4})(?!\d)", lambda n: (int(n[0]) / 1000, int(n[1]) / 1000)),
)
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
        if len(storeys) > 1:
            # The top floor shows the stair that arrives there. It does not go up any further.
            storeys[-1]["stair"] = None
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
        walls = filled_walls(drawn) or wall_shape(drawn)
        if walls.is_empty:
            raise Reader_Error(
                f"The wall lines in {Path(path).name} do not close. Draw both sides of every "
                "wall, and close the ends at doors and windows."
            )
        walls, openings = find_openings(walls, drawn)
        rooms, outline = find_rooms(walls, [opening["shape"] for opening in openings])
        rooms, openings = join_rooms(rooms, openings, drawn["name"])
        if not rooms:
            raise Reader_Error(
                f"No closed rooms were found in {Path(path).name}. Check that the outside walls make a closed outline."
            )
        records = []
        for polygon in sorted(rooms, key=lambda room: (-round(room.centroid.y), room.centroid.x)):
            name, area = name_inside(polygon, drawn["name"])
            record = room_record(len(records) + 1, number, name, polygon)
            records.append(record)
            if area and abs(record["area"] - area) > max(1, 0.15 * area):
                notes.append(
                    f"{name} is {record['area']:.0f} m² here, but the drawing says {area:.0f} m². Check its walls."
                )
        unnamed = sum(record["name"].startswith("Room ") for record in records)
        if unnamed:
            notes.append(
                f"{unnamed} {'room has' if unnamed == 1 else 'rooms have'} no name in the drawing. Name them below."
            )
        set_heights(openings, drawn, self.ceiling)
        stair = find_stair(drawn, rooms)
        if drawn["stair"] and not stair:
            notes.append("The stair could not be read, so it is left out.")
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
            "stair": stair,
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
    drawn |= {"layers": set(), "fill": [], "other_fill": [], "tall": [], "size": []}

    def add(entity, kind):
        if entity.dxftype() in {"TEXT", "MTEXT"}:
            text = entity.plain_text() if hasattr(entity, "plain_text") else entity.dxf.text
            middle = getattr(entity.dxf, "align_point", None) or entity.dxf.insert
            if entity.dxftype() == "MTEXT":
                middle = middle_of_text(entity)
            words = " ".join(text.split())
            if words:
                drawn["name"].append((float(middle[0]), float(middle[1]), words))
            return
        if entity.dxftype() == "HATCH":
            if entity.dxf.solid_fill and kind in {"wall", "column", None}:
                parts = filled_parts(entity)
                if kind:
                    drawn["fill"] += parts
                else:
                    drawn["other_fill"].append(MultiPolygon(parts))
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
            named = layer_kind(entity.dxf.name)
            # A toilet called "wall hung" is no wall, so a name only counts for doors and windows here.
            block_kind = kind or (named if named in {"door", "window"} or entity.dxf.layer == "0" else None)
            if block_kind in {"door", "window"} and depth == 0:
                note_size(entity, drawn)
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
            known = len(drawn["window"])
            visit(entity, kind)
            if re.search(TALL_GLASS, entity.dxf.layer.lower()):
                drawn["tall"] += drawn["window"][known:]
    return to_metres(drawn, drawing.units)


def middle_of_text(entity):
    """Programs place a longer text by one of its corners, which can lie in the wall beside the room."""
    corner, high = (entity.dxf.attachment_point - 1) % 3, entity.dxf.char_height
    wide = entity.dxf.get("width") or 0.6 * high * max(map(len, entity.plain_text().split("\n")))
    down = ((entity.dxf.attachment_point - 1) // 3 - 1) * high * 0.7
    return entity.dxf.insert.x + (1 - corner) * wide / 2, entity.dxf.insert.y + down


def filled_parts(hatch):
    """The filled areas of a hatch. A ring inside another ring is a hole in it."""
    try:
        paths = list(ezdxf.path.from_hatch(hatch))
    except (TypeError, ValueError, ezdxf.DXFError):
        return []
    whole = Polygon()
    for path in paths:
        points = [(point.x, point.y) for point in path.flattening(5, segments=8)]
        if len(points) >= 4:
            whole = whole.symmetric_difference(Polygon(points).buffer(0))
    return polygons_of(whole)


def note_size(entity, drawn):
    """Keep the size that stands in the name of a door or window, with the place of its symbol."""
    for pattern, sizes in SIZES:
        found = re.search(pattern, entity.dxf.name.lower())
        if found:
            drawn["size"].append((float(entity.dxf.insert.x), float(entity.dxf.insert.y), *sizes(found.groups())))
            return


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
    shapes = [*drawn["wall"], *drawn["wall_line"], *drawn["fill"]]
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
    for kind in ("wall", "wall_line", "column", "door", "window", "stair", "fill", "other_fill", "tall"):
        drawn[kind] = [
            scale_shape(shape.simplify(0.002 / factor), factor, factor, origin=(0, 0)) for shape in drawn[kind]
        ]
    drawn["name"] = [(x * factor, y * factor, words) for x, y, words in drawn["name"]]
    drawn["size"] = [(x * factor, y * factor, wide, high) for x, y, wide, high in drawn["size"]]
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


def filled_walls(drawn):
    """
    The walls of a drawing that fills them in, as Revit does. The fill shows what is really cut, so
    lines without a fill, such as a low wall outside, only count when a door or window stands in them.
    """
    fill = unary_union(drawn["fill"])
    if fill.area < 2:
        return None
    # Columns and lift shafts are often filled on another layer, all in one go. Most of them touch a wall.
    near = fill.buffer(0.05)
    pieces = [fill, *drawn["column"]]
    for group in drawn["other_fill"]:
        parts = [part for part in polygons_of(group) if part.area < 6]
        touching = [part for part in parts if part.intersects(near)]
        pieces += parts if len(touching) > 0.5 * len(parts) else touching
    solid = unary_union(pieces)
    symbols = unary_union([*drawn["door"], *drawn["window"]])
    for strip_of_wall in double_lines(drawn["wall_line"]):
        inside = strip_of_wall.buffer(-0.02)
        if (
            strip_of_wall.intersection(solid).area < 0.3 * strip_of_wall.area
            and symbols.intersection(inside).length > 1
        ):
            pieces.append(strip_of_wall)
    return unary_union(pieces).buffer(0.015, join_style="mitre").buffer(-0.015, join_style="mitre")


def tracks(lines, bridge):
    """
    The straight lines in each direction, as (distance from zero, start, end) along that direction.
    Pieces on one line belong together when the gap between them is smaller than `bridge`.
    """
    segments = {}
    for line in lines:
        points = np.array(line.coords)[:, :2]
        for a, b in zip(points, points[1:], strict=False):
            if np.hypot(*(b - a)) < 0.05:
                continue
            turn = round(np.degrees(np.arctan2(*(b - a)[::-1])) % 180) % 180
            along, across = directions(turn)
            segments.setdefault((turn, round(float(a @ across), 2)), []).append(
                sorted((float(a @ along), float(b @ along)))
            )
    found = {}
    for (turn, offset), pieces in segments.items():
        whole = []
        for low, high in sorted(pieces):
            if whole and low <= whole[-1][1] + bridge:
                whole[-1][1] = max(whole[-1][1], high)
            else:
                whole.append([low, high])
        found.setdefault(turn, []).extend((offset, low, high) for low, high in whole)
    return found


def directions(turn):
    way = np.radians(turn)
    return np.array([np.cos(way), np.sin(way)]), np.array([-np.sin(way), np.cos(way)])


def double_lines(lines):
    """Long pairs of lines as far apart as the two sides of a wall. Windows may interrupt the lines."""
    pairs = []
    for turn, found in tracks(lines, 2.5).items():
        along, across = directions(turn)
        found = sorted(line for line in found if line[2] - line[1] > 1.5)
        for index, (offset, low, high) in enumerate(found):
            for other, start, end in found[index + 1 :]:
                if other - offset > 0.4:
                    break
                start, end = max(low, start), min(high, end)
                if other - offset > 0.1 and end - start > 1.5:
                    corners = ((start, offset), (end, offset), (end, other), (start, other))
                    pairs.append(Polygon([along * x + across * y for x, y in corners]))
    return pairs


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
        cut = (window_place(walls, cluster) if kind == "window" else None) or crossing(walls, cluster)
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
            part = shape.intersection(gap.buffer(0.03))
            inside = part.length
            # The frame of a door reaches from one side to the other. An open door leaf that hangs into the
            # way of another wall does not.
            if rule and span(part, gap) < 0.7:
                continue
            if inside > max(touch, 0.03):
                kind, touch = name, inside
        if kind or not rule:
            found.append((gap, kind or "opening", bool(kind)))
    # A gap with a symbol wins over one without, and a small gap wins over one that reaches further.
    for gap, kind, _ in sorted(found, key=lambda item: (not item[2], item[0].area)):
        if not any(gap.intersection(other).area > 0.05 * gap.area for other in taken):
            taken.append(gap)
            openings.append(make_opening(gap, kind))

    # NOTE: STEP 3 - Doors and windows between walls that do not end neatly opposite each other
    for cluster, kind in clusters:
        gap = symbol_gap(walls, cluster)
        if gap and not any(gap.intersection(other).area > 0.05 * gap.area for other in taken):
            taken.append(gap)
            openings.append(make_opening(gap, kind))
    return walls, openings


def symbol_gap(walls, cluster):
    """The place of a long flat symbol when it reaches a wall at both of its ends."""
    rectangle = cluster.minimum_rotated_rectangle
    if not isinstance(rectangle, Polygon):
        return None
    points = np.array(rectangle.exterior.coords)[:4]
    sides = side_lengths(rectangle)
    if sides[0] < sides[1]:
        points, sides = np.roll(points, -1, axis=0), sides[::-1]
    long, deep = sides
    if long < 0.6 or not 0.05 < deep <= WALL_THICKNESS[1] or long < 2 * deep or long > WIDEST_OPENING:
        return None
    along = (points[1] - points[0]) / long
    a, b, c, d = points
    ends = []
    for near, far, out in ((d, a, -along), (b, c, along)):
        # Start a little inside, because a frame may stand into the wall.
        hits = polygons_of(walls.intersection(strip(near - out * 0.1, far - out * 0.1, out, 0.25)))
        if not hits:
            return None
        corners = np.concatenate([np.array(part.exterior.coords) for part in hits])
        ends.append(float(((corners - near) @ out).min()))
    gap = Polygon([a - along * ends[0], b + along * ends[1], c + along * ends[1], d - along * ends[0]])
    return gap if walls.intersection(gap.buffer(-0.02)).area < 0.1 * gap.area else None


def span(part, gap):
    """How much of the way from wall to wall a symbol covers. A gap starts with the wall end that it leaves."""
    corners = np.array(gap.exterior.coords)
    way = corners[2] - corners[1]
    reach = float(np.hypot(*way))
    points = [np.array(line.coords)[:, :2] for line in lines_of(part) if not line.is_empty and hasattr(line, "coords")]
    if not points or not reach:
        return 0.0
    along = (np.concatenate(points) - corners[1]) @ way / reach
    return float(along.max() - along.min()) / reach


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


def window_place(walls, cluster):
    """
    The place of a window in a wall that is drawn thinner there, for example with only the wall below
    the window or the cladding outside. The wall at both ends of the window tells how thick it is.
    """
    rectangle = cluster.minimum_rotated_rectangle
    if not isinstance(rectangle, Polygon):
        return None
    points = np.array(rectangle.exterior.coords)[:4]
    long, deep = side_lengths(rectangle)
    if long < deep:
        points, long, deep = np.roll(points, -1, axis=0), deep, long
    if long < 0.4 or long < 1.5 * deep or long > WIDEST_OPENING:
        return None
    along, across = (points[1] - points[0]) / long, (points[2] - points[1]) / max(deep, 1e-6)

    def piece(x1, x2, y1, y2):
        return Polygon([points[0] + along * x + across * y for x, y in ((x1, y1), (x2, y1), (x2, y2), (x1, y2))])

    low, high = -0.2, deep + 0.2
    for x1, x2 in ((-0.08, -0.05), (long + 0.05, long + 0.08)):
        middle = piece(x1, x2, 0, deep)
        beside = [part for part in polygons_of(walls.intersection(piece(x1, x2, low, high))) if part.intersects(middle)]
        if not beside:
            return None
        places = (np.concatenate([np.array(part.exterior.coords) for part in beside]) - points[0]) @ across
        low, high = max(low, places.min()), min(high, places.max())
    if high - low > 0.42:
        # The window sits between two walls that run on past it.
        low, high = max(low, 0.0), min(high, deep)
    if high - low < WALL_THICKNESS[0]:
        return None
    start, end = 0.0, long
    space = piece(0, long, low, high)
    empty = [part for part in polygons_of(space.difference(walls)) if part.area > 0.02]
    if empty:
        places = (np.concatenate([np.array(part.exterior.coords) for part in empty]) - points[0]) @ along
        start, end = max(0.0, places.min()), min(long, places.max())
    return piece(start, end, low, high) if end - start >= 0.4 else None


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
    """The name of a room, and the area that the drawing gives with it, if any."""
    inside = [(x, y, words) for x, y, words in names if polygon.contains(Point(x, y))]
    areas = []
    for x, y, words in inside:
        found = re.fullmatch(r"\D{0,8}?([\d.,]+) ?(m²|m2|sqm|sq\.? ?m)", words.strip(), re.I)
        if found and re.fullmatch(r"\d+([.,]\d+)?", found[1]):
            areas.append((x, y, float(found[1].replace(",", "."))))
    known = []
    for x, y, words in inside:
        if not re.search(r"[A-Za-zÀ-ž]{2,}|\b[A-Z]/[A-Z]\b", words) or re.fullmatch(
            r"[\d.,x×\s]*(m²|m2|sqm|sq\.? ?m|mm|m)?", words
        ):
            continue
        near = min(areas, key=lambda item: np.hypot(item[0] - x, item[1] - y), default=None)
        area = near[2] if near and np.hypot(near[0] - x, near[1] - y) < 1.2 else 0
        known.append((room_kind(words) == "room", len(words) > 30, -area, words))
    if not known:
        return "", 0
    # Of two names in one open space, such as a lounge and a lift, the larger one names it.
    words = min(known, key=lambda item: item[:3])[3]
    name = re.sub(r"\s*[\d.,]+\s*(m²|m2|sqm|sq\.? ?m)\b.*$", "", words, flags=re.I).strip()
    # Such a space holds the area of both.
    return name.capitalize() if name.isupper() and "/" not in name else name, -sum(item[2] for item in known)


def join_rooms(rooms, openings, names):
    """
    A wide gap without a door can lie inside one room, such as the way in to a bedroom. The area in the
    drawing tells: a part without a name joins the room beside it when that brings it closer.
    """
    rooms, kept = list(rooms), []
    for opening in openings:
        beside = [room for room in rooms if room.intersection(opening["shape"].buffer(0.05)).area > 0.01]
        if opening["kind"] == "opening" and len(beside) == 2:
            (name, area), (other, other_area) = (name_inside(room, names) for room in beside)
            if bool(name) != bool(other):
                known = 0 if name else 1
                area, now = area or other_area, beside[known].area
                if area and abs(now + beside[1 - known].area - area) < abs(now - area):
                    whole = unary_union([*beside, opening["shape"].buffer(0.012, join_style="mitre")])
                    rooms = [room for room in rooms if room not in beside] + polygons_of(whole)
                    continue
        kept.append(opening)
    named = [room for room in rooms if name_inside(room, names)[0]]
    if named:
        # Without a name and too small to stand in: a corner between walls, not a room.
        rooms = [room for room in rooms if room.area >= 1.5 or room in named]
    return rooms, kept


def set_heights(openings, drawn, ceiling):
    """A drawing from above shows no heights, but the names of doors and windows often give their size."""
    sized = []
    for opening in openings:
        middle = opening["shape"].centroid
        near = [(np.hypot(x - middle.x, y - middle.y), high) for x, y, wide, high in drawn["size"]
                if abs(wide - opening["width"]) < 0.35]  # fmt: skip
        reach, high = min(near, default=(9, 0))
        if reach < opening["width"] / 2 + 0.5 and 0.3 <= high and opening["kind"] != "opening":
            sized.append((opening, min(high, ceiling)))
            if opening["kind"] == "door":
                opening["head"] = min(high, ceiling)
    # Windows are usually as high as the tallest door beside them.
    top = max([2.1, *[opening["head"] for opening in openings if opening["kind"] == "door"]])
    for opening, high in sized:
        if opening["kind"] == "window":
            opening["head"] = max(top, high)
            opening["sill"] = round(opening["head"] - high, 3)
    tall = unary_union(drawn["tall"])
    for opening in openings:
        if opening["kind"] == "window" and tall.intersection(opening["shape"]).length > 0.5 * opening["width"]:
            opening["sill"], opening["head"] = 0.0, ceiling


def find_stair(drawn, rooms):
    """
    The stair as one or more straight flights, in the order in which they go up. It starts at the end
    nearest to the word UP, or at the flight with the zigzag line, where the drawing cuts the stair.
    """
    inside = unary_union(rooms).buffer(0.3)
    lines = [line for line in drawn["stair"] if line.intersects(inside)]
    if not lines:
        return None
    flights = find_flights(lines, inside)
    ups = [Point(x, y) for x, y, words in drawn["name"] if re.search(r"\bup\b", words, re.I)]
    if len(flights) > 1:
        return join_flights(flights, lines, ups)
    x1, y1, x2, y2 = unary_union(lines).bounds
    # Wider than this it is no single flight.
    if not 0.6 <= min(x2 - x1, y2 - y1) <= 3 or max(x2 - x1, y2 - y1) < 1.5:
        return None
    if y2 - y1 >= x2 - x1:
        ends = [((x1 + x2) / 2, y1), ((x1 + x2) / 2, y2)]
    else:
        ends = [(x1, (y1 + y2) / 2), (x2, (y1 + y2) / 2)]
    if ups and min(up.distance(Point(ends[1])) for up in ups) < min(up.distance(Point(ends[0])) for up in ups):
        ends.reverse()
    return {"box": [round(v, 3) for v in (x1, y1, x2, y2)], "start": list(ends[0]), "end": list(ends[1])}


def find_flights(lines, inside):
    """Rows of lines of the same length and the same distance: the steps of one straight flight."""
    # The zigzag line cuts some steps in two, so small gaps are bridged.
    steps = {
        turn: [step for step in found if 0.6 <= step[2] - step[1] <= 2.5] for turn, found in tracks(lines, 0.15).items()
    }
    flights = []
    for turn, found in steps.items():
        rows = []
        for step in sorted(found):
            row = next((row for row in rows if 0.18 <= step[0] - row[-1][0] <= 0.4
                        and abs(row[-1][1] - step[1]) < 0.12 and abs(row[-1][2] - step[2]) < 0.12), None)  # fmt: skip
            if row:
                row.append(step)
            else:
                rows.append([step])
        along, across = directions(turn)
        for row in rows:
            low, high = np.median([step[1] for step in row]), np.median([step[2] for step in row])
            start, end = (along * (low + high) / 2 + across * offset for offset in (row[0][0], row[-1][0]))
            if len(row) >= 4 and inside.contains(Point((start + end) / 2)):
                flights.append({"start": start, "end": end, "width": float(high - low), "steps": len(row) - 1})
    return flights


def join_flights(flights, lines, ups):
    """Put the flights in the order in which a person walks them."""
    if len(flights) > 4:
        return None
    best = None
    for order in permutations(flights):
        for turned in product((False, True), repeat=len(order)):
            path = [{**flight, "start": flight["end"], "end": flight["start"]} if turn else flight
                    for flight, turn in zip(order, turned, strict=True)]  # fmt: skip
            reach = [float(np.hypot(*(after["start"] - before["end"]))) for before, after in pairwise(path)]
            if best is None or sum(reach) < best[0] - 1e-6:
                best = sum(reach), max(reach), path
    _, furthest, path = best
    if furthest > 2.5:
        return None
    ways = [(flight["end"] - flight["start"]) / np.hypot(*(flight["end"] - flight["start"])) for flight in path]
    first, last = (LineString([path[index]["start"], path[index]["end"]]).buffer(0.6) for index in (0, -1))
    zigzag = []
    for line in lines:
        points = np.array(line.coords)[:, :2]
        way = (points[-1] - points[0]) / max(np.hypot(*(points[-1] - points[0])), 1e-9)
        if all(0.1 < abs(way @ other) < 0.995 for other in ways):
            zigzag.append(line)
    if ups:
        starts_last = min(up.distance(Point(path[-1]["end"])) for up in ups) < min(
            up.distance(Point(path[0]["start"])) for up in ups
        )
    else:
        starts_last = sum(last.contains(line) for line in zigzag) > sum(first.contains(line) for line in zigzag)
    if starts_last:
        path = [{**flight, "start": flight["end"], "end": flight["start"]} for flight in reversed(path)]
    return {
        "flights": [
            {
                "start": [round(float(value), 3) for value in flight["start"]],
                "end": [round(float(value), 3) for value in flight["end"]],
                "width": round(flight["width"], 3),
                "steps": flight["steps"],
            }
            for flight in path
        ]
    }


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
    stair = storey["stair"]
    for flight in (stair or {}).get("flights", [stair] if stair else []):
        flight["start"], flight["end"] = move(flight["start"]), move(flight["end"])
    if stair and "box" in stair:
        x1, y1, x2, y2 = stair["box"]
        stair["box"] = [x1 + dx, y1 + dy, x2 + dx, y2 + dy]
