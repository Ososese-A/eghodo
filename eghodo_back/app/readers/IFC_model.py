"""
Reads a building model saved as IFC. The faces come straight from the model, so a wall is exactly
where the architect put it. Rooms come from the model's spaces, or from the walls when there are none.
"""

from pathlib import Path

import numpy as np
from shapely.geometry import LineString, MultiPoint, Polygon
from shapely.ops import polygonize, unary_union

from app.readers.Reader_base import Reader_base, Reader_Error, find_rooms, rings, room_record
from app.utils.face_action import Face, polygons_of

KINDS = (
    ("IfcWall", "wall"), ("IfcColumn", "column"), ("IfcBeam", "beam"), ("IfcMember", "beam"),
    ("IfcPlate", "wall"), ("IfcCurtainWall", "wall"), ("IfcRoof", "roof"), ("IfcStair", "stair"),
    ("IfcRamp", "stair"), ("IfcSlab", "slab"), ("IfcCovering", "slab"), ("IfcWindow", "window"),
    ("IfcDoor", "door"), ("IfcRailing", "fitting"), ("IfcFurni", "furniture"),
    ("IfcSanitary", "furniture"), ("IfcFlowTerminal", "furniture"),
)  # fmt: skip
SKIP = ("IfcSpace", "IfcOpeningElement", "IfcSite", "IfcGrid", "IfcAnnotation", "IfcVirtualElement")
MOST_FACES = 60_000


class IFC_model(Reader_base):
    label = "IFC building model"
    endings = (".ifc",)

    def read(self, paths):
        import ifcopenshell
        import ifcopenshell.geom

        path = Path(paths[0])
        try:
            model = ifcopenshell.open(str(path))
        except (OSError, RuntimeError, ifcopenshell.Error) as error:
            raise Reader_Error(f"{path.name} is not an IFC file that can be read.") from error
        meshes = list(read_meshes(ifcopenshell, model))
        parts = [part for part in meshes if not part["class"].startswith(SKIP)]
        if not any(part["kind"] == "wall" for part in parts):
            raise Reader_Error(f"{path.name} has no walls with a shape in it.")
        levels = storey_levels(ifcopenshell, model, parts)
        shift = lowest_corner(parts)
        for part in meshes:
            part["points"] = part["points"] - shift
        levels = [(name, height - shift[2]) for name, height in levels]

        for part in parts:
            part["storey"] = storey_of(part, levels)
        # Foundations and roofs are often storeys of their own. Only floors that people live on
        # have doors or windows, and the rest belongs to the nearest of those.
        walled = {part["storey"] for part in parts if part["kind"] in {"wall", "column"}}
        lived_in = {part["storey"] for part in parts if part["kind"] in {"door", "window"}} & walled
        used = sorted(lived_in or walled)
        for part in parts:
            if part["storey"] < used[0]:
                part["kind"] = "base"
            elif part["storey"] > used[-1]:
                part["kind"] = "roof"
            part["storey"] = max((new for new, old in enumerate(used) if old <= part["storey"]), default=0)
        levels = [levels[number] for number in used]

        spaces = [part for part in meshes if part["class"] == "IfcSpace"]
        storeys, problems = [], []
        for number, (name, height) in enumerate(levels):
            storeys.append(make_storey(number, name, height, levels, parts, spaces))
            if not storeys[-1]["rooms"]:
                problems.append(f"{name}: no closed rooms were found.")
        return {
            "source": "ifc",
            "storeys": storeys,
            "problems": problems,
            "faces": place_ceilings(make_faces(parts), levels),
        }


def read_meshes(ifcopenshell, model):
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    settings.set("weld-vertices", True)
    settings.set("apply-default-materials", True)
    products = [thing for thing in model.by_type("IfcProduct") if thing.Representation]
    if not products:
        return
    iterator = ifcopenshell.geom.iterator(settings, model, 1, include=products)
    if not iterator.initialize():
        return
    while True:
        shape = iterator.get()
        product = model.by_id(shape.id)
        points = np.array(shape.geometry.verts, dtype=float).reshape(-1, 3)
        triangles = np.array(shape.geometry.faces, dtype=int).reshape(-1, 3)
        if len(triangles):
            looks = list(shape.geometry.materials)
            glass = [bool(getattr(look, "transparency", 0) and look.transparency > 0.3) for look in looks]
            ids = np.array(shape.geometry.material_ids, dtype=int)
            clear = np.array([0 <= index < len(glass) and glass[index] for index in ids]) \
                if len(ids) == len(triangles) else np.zeros(len(triangles), bool)  # fmt: skip
            yield {
                "id": product.GlobalId,
                "class": product.is_a(),
                "kind": next((kind for start, kind in KINDS if product.is_a().startswith(start)), "fitting"),
                "name": (getattr(product, "LongName", None) or product.Name or product.is_a()).strip(),
                "points": points,
                "triangles": outwards(points, triangles),
                "clear": clear,
                "storey": None,
            }  # fmt: skip
        if not iterator.next():
            break


def outwards(points, triangles):
    """Some programs write a solid inside out. Its volume is then negative, so turn it around."""
    a, b, c = (points[triangles[:, index]] - points.mean(0) for index in range(3))
    volume = np.einsum("ij,ij->i", a, np.cross(b, c)).sum()
    return triangles[:, ::-1] if volume < 0 else triangles


def storey_levels(ifcopenshell, model, parts):
    import ifcopenshell.util.placement as placement
    import ifcopenshell.util.unit as unit

    scale = unit.calculate_unit_scale(model)
    levels = []
    for storey in model.by_type("IfcBuildingStorey"):
        height = (storey.Elevation or 0) * scale
        if storey.ObjectPlacement:
            height = placement.get_local_placement(storey.ObjectPlacement)[2, 3] * scale
        levels.append((storey.LongName or storey.Name or "Floor", float(height)))
    if not levels:
        bottom = min(part["points"][:, 2].min() for part in parts if part["kind"] == "wall")
        levels = [("Ground floor", float(bottom))]
    return sorted(levels, key=lambda level: level[1])


def lowest_corner(parts):
    walls = [part["points"] for part in parts if part["kind"] == "wall"]
    low = np.concatenate(walls).min(0)
    return np.array([low[0], low[1], 0.0])


def storey_of(part, levels):
    """The storey a thing stands on. A slab belongs to the floor that it carries."""
    points = part["points"]
    height = points[:, 2].max() if part["kind"] == "slab" else points[:, 2].min()
    below = [number for number, (_, level) in enumerate(levels) if level <= height + 0.35]
    return below[-1] if below else 0


def slice_outline(part, height):
    """The outline that a level cut makes through a mesh."""
    corners = part["points"][part["triangles"]]
    above = corners[:, :, 2] > height
    crossed = corners[above.any(1) & ~above.all(1)]
    lines = []
    for triangle in crossed:
        ends = []
        for index in range(3):
            first, second = triangle[index], triangle[(index + 1) % 3]
            if (first[2] > height) != (second[2] > height):
                part_way = (height - first[2]) / (second[2] - first[2])
                ends.append(np.round(first[:2] + (second[:2] - first[:2]) * part_way, 5))
        if len(ends) == 2 and not np.allclose(*ends):
            lines.append(LineString(ends))
    return unary_union(list(polygonize(unary_union(lines)))) if lines else None


def make_storey(number, name, height, levels, parts, spaces):
    above = levels[number + 1][1] if number + 1 < len(levels) else None
    here = [part for part in parts if part["storey"] == number]
    walls = [part for part in here if part["kind"] in {"wall", "column"}]
    tallest = max((part["points"][:, 2].max() for part in walls), default=height + 3)
    to_next = (above - height) if above else max(2.2, tallest - height)
    openings = [
        opening
        for index, part in enumerate((p for p in here if p["kind"] in {"door", "window"}), 1)
        if (opening := make_opening(part, number, index, height))
    ]
    # Above the sills, so that windows are gaps too, and below the heads of the doors.
    cuts = [slice_outline(part, height + 1.2) for part in walls]
    solid = unary_union([cut for cut in cuts if cut is not None])
    gaps = [Polygon(opening["shape"]) for opening in openings]
    drawn_rooms, outline = find_rooms(solid, gaps) if not solid.is_empty else ([], solid)

    inside = [space for space in spaces if height - 0.3 <= space["points"][:, 2].min() < height + 1.0]
    records = []
    for space in inside:
        floor = footprint(space)
        if floor and floor.area > 0.5:
            records.append(room_record(len(records) + 1, number, space["name"], floor))
    if not records:
        records = [room_record(index, number, "", room) for index, room in enumerate(drawn_rooms, 1)]
    if inside:
        outline = unary_union([outline, *[footprint(space).buffer(0.01) for space in inside]])
    ceiling = min((space["points"][:, 2].max() - height for space in inside), default=to_next - 0.15)
    return {
        "name": name,
        "elevation": round(float(height), 3),
        "floor_to_floor": round(float(to_next), 3),
        "ceiling": round(float(max(2.0, ceiling)), 3),
        "walls": rings(solid),
        "outline": rings(outline),
        "openings": openings,
        "rooms": records,
        "stair": None,
    }


def footprint(part):
    a, b, c = (part["points"][part["triangles"][:, index]] for index in range(3))
    normal = np.cross(b - a, c - a)
    level = np.abs(normal[:, 2]) > 0.9 * np.maximum(np.linalg.norm(normal, axis=1), 1e-12)
    flat = [Polygon(np.stack([a[i, :2], b[i, :2], c[i, :2]])) for i in np.flatnonzero(level)]
    shape = unary_union([piece.buffer(1e-4) for piece in flat]).buffer(-1e-4)
    return max(polygons_of(shape), key=lambda piece: piece.area, default=None)


def make_opening(part, storey, index, height):
    hull = MultiPoint(part["points"][:, :2]).convex_hull
    if hull.geom_type != "Polygon":
        return None
    corners = np.array(hull.minimum_rotated_rectangle.exterior.coords)[:4]
    first, second = (float(np.hypot(*(corners[i + 1] - corners[i]))) for i in range(2))
    if first < second:
        corners, first, second = np.roll(corners, -1, axis=0), second, first
    return {
        "id": f"S{storey}-O{index}",
        "name": part["name"],
        "kind": part["kind"],
        "shape": [[round(float(x), 4), round(float(y), 4)] for x, y in corners],
        "width": round(first, 3),
        "depth": round(second, 3),
        "sill": round(max(0.0, float(part["points"][:, 2].min() - height)), 3),
        "head": round(float(part["points"][:, 2].max() - height), 3),
    }


def make_faces(parts):
    faces = []
    for part in parts:
        faces += flat_parts(part)
        if len(faces) > MOST_FACES:
            raise Reader_Error("This model has too much detail. Save it again without furniture and equipment.")
    return faces


def flat_parts(part):
    """Join the triangles that lie in one plane and touch each other into flat faces."""
    a, b, c = (part["points"][part["triangles"][:, index]] for index in range(3))
    normal = np.cross(b - a, c - a)
    size = np.linalg.norm(normal, axis=1)
    keep = size > 1e-9
    normal = normal[keep] / size[keep, None]
    corners = np.stack([a[keep], b[keep], c[keep]], axis=1)
    clear = part["clear"][keep]
    offset = np.einsum("ij,ij->i", normal, corners[:, 0])
    groups = {}
    for index, key in enumerate(zip(*np.round(normal * 200).astype(int).T, np.round(offset * 500).astype(int),
                                    clear, strict=True)):  # fmt: skip
        groups.setdefault(key, []).append(index)
    faces = []
    for members in groups.values():
        look = normal[members].mean(0)
        look /= np.linalg.norm(look)
        if abs(look[2]) > 0.999:
            u = np.array([1.0, 0, 0]) if look[2] > 0 else np.array([0, 1.0, 0])
        else:
            u = np.cross([0, 0, 1.0], look)
            u /= np.linalg.norm(u)
        v = np.cross(look, u)
        origin = corners[members[0], 0]
        flat = [Polygon(np.stack([(corners[i] - origin) @ u, (corners[i] - origin) @ v], axis=1)) for i in members]
        shape = unary_union([piece for piece in flat if piece.is_valid]).buffer(0)
        for polygon in polygons_of(shape):
            polygon = polygon.simplify(0.001)
            if polygon.area < 1e-4:
                continue
            kind, material = look_of(part["kind"], look, bool(clear[members[0]]))
            faces.append(
                Face(kind=kind, material=material, storey=part["storey"], origin=origin, u=u, v=v,
                     polygon=polygon, element=part["id"], extra={"name": part["name"]})
            )  # fmt: skip
    return faces


def place_ceilings(faces, levels):
    """The underside of a slab or flat roof is the ceiling of the storey below it."""
    for face in faces:
        if face.kind == "floor" and face.origin[2] > levels[face.storey][1] + 1.2:
            # The top of a hung ceiling, which nobody walks on.
            face.kind, face.material = "roof", "ceiling"
        if face.kind not in {"ceiling", "roof"} or face.normal[2] > -0.999:
            continue
        below = [number for number, (_, height) in enumerate(levels) if height + 1.2 < face.origin[2]]
        if below:
            face.kind, face.material, face.storey = "ceiling", "ceiling", below[-1]
        else:
            face.kind, face.material = "base", "wall"
    return faces


def look_of(kind, normal, clear):
    if clear:
        return "glass", "glass"
    if kind == "slab":
        if normal[2] > 0.7:
            return "floor", "floor"
        return ("ceiling", "ceiling") if normal[2] < -0.7 else ("reveal", "wall")
    if kind == "roof":
        return "roof", "roof"
    if kind == "door":
        return "fitting", "door"
    if kind == "window":
        return "fitting", "frame"
    return {
        "base": ("base", "wall"),
        "stair": ("stair", "stair"),
        "furniture": ("furniture", "furniture"),
        "fitting": ("fitting", "frame"),
        "column": ("column", "wall"),
        "beam": ("beam", "wall"),
    }.get(kind, ("wall", "wall"))
