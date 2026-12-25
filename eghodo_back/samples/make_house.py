"""
Makes the test house: a three-bedroom terrace on two floors, as DXF plans, an IFC model and a site
scan. The scan is of the house "as built", with mistakes put in on purpose, so the snag report can
be checked against what is really wrong.

    python samples/make_house.py            makes everything in samples/house
"""

import json
import sys
from pathlib import Path

import ezdxf
import numpy as np
from shapely.geometry import box
from shapely.ops import unary_union

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

OUT = Path(__file__).resolve().parent / "house"
OUTER, INNER = 0.225, 0.15
FLOOR_TO_FLOOR, CEILING = 3.15, 3.0
W, D = 9.0, 10.5

# A wall is (id, x1, y1, x2, y2) as a filled rectangle.
# An opening is (id, kind, wall id, start along the wall, width, sill, head).
GROUND = {
    "walls": [
        ("G-south", 0, 0, W, OUTER), ("G-north", 0, D - OUTER, W, D),
        ("G-west", 0, 0, OUTER, D), ("G-east", W - OUTER, 0, W, D),
        ("G-living-hall", 5.40, 0, 5.55, 5.35), ("G-middle", 0, 5.20, W, 5.35),
        ("G-dining-kitchen", 4.40, 5.20, 4.55, D), ("G-kitchen-south", 4.40, 7.10, W, 7.25),
        ("G-toilet-west", 7.20, 5.20, 7.35, 7.25),
    ],
    "openings": [
        ("G-W1", "window", "G-south", 1.40, 2.40, 0.6, 2.4), ("G-D1", "door", "G-south", 6.10, 1.00, 0, 2.1),
        ("G-W2", "window", "G-west", 1.60, 1.80, 0.9, 2.1), ("G-W3", "window", "G-west", 7.00, 1.80, 0.9, 2.1),
        ("G-D2", "door", "G-north", 1.20, 1.80, 0, 2.1), ("G-W4", "window", "G-north", 5.90, 1.80, 1.05, 2.1),
        ("G-W5", "window", "G-east", 5.95, 0.60, 1.5, 2.1), ("G-D3", "door", "G-living-hall", 3.90, 0.90, 0, 2.1),
        ("G-O1", "opening", "G-middle", 1.50, 1.80, 0, 2.4), ("G-D4", "door", "G-middle", 5.85, 0.90, 0, 2.1),
        ("G-D5", "door", "G-kitchen-south", 5.10, 0.90, 0, 2.1), ("G-D6", "door", "G-toilet-west", 5.55, 0.75, 0, 2.1),
        ("G-D7", "door", "G-dining-kitchen", 7.90, 0.90, 0, 2.1),
    ],
    "rooms": [
        ("Living room", 2.6, 2.6), ("Hall", 6.6, 2.6), ("Dining", 2.2, 7.8), ("Lobby", 6.2, 6.2),
        ("Guest toilet", 8.0, 6.2), ("Kitchen", 6.6, 8.8),
    ],
}  # fmt: skip
FIRST = {
    "walls": [
        ("F-south", 0, 0, W, OUTER), ("F-north", 0, D - OUTER, W, D),
        ("F-west", 0, 0, OUTER, D), ("F-east", W - OUTER, 0, W, D),
        ("F-master-landing", 5.40, 0, 5.55, 5.35), ("F-middle", 0, 5.20, W, 5.35),
        ("F-bath-lobby", 3.60, 5.20, 3.75, 6.95), ("F-beds", 0, 6.80, W, 6.95),
        ("F-bath-east", 7.00, 5.20, 7.15, 6.95), ("F-bed-bed", 4.60, 6.80, 4.75, D),
    ],
    "openings": [
        ("F-W1", "window", "F-south", 1.40, 2.40, 0.9, 2.1), ("F-W2", "window", "F-south", 6.40, 1.20, 0.9, 2.1),
        ("F-W3", "window", "F-west", 1.60, 1.80, 0.9, 2.1), ("F-W4", "window", "F-west", 5.80, 0.60, 1.5, 2.1),
        ("F-W5", "window", "F-north", 1.40, 1.80, 0.9, 2.1), ("F-W6", "window", "F-north", 6.00, 1.80, 0.9, 2.1),
        ("F-W7", "window", "F-east", 5.80, 0.60, 1.5, 2.1), ("F-D1", "door", "F-master-landing", 4.05, 0.90, 0, 2.1),
        ("F-O1", "opening", "F-middle", 5.75, 1.10, 0, 2.4), ("F-D2", "door", "F-middle", 1.20, 0.75, 0, 2.1),
        ("F-D3", "door", "F-beds", 3.70, 0.80, 0, 2.1), ("F-D4", "door", "F-beds", 5.30, 0.90, 0, 2.1),
        ("F-D5", "door", "F-bath-east", 5.70, 0.75, 0, 2.1),
    ],
    "rooms": [
        ("Master bedroom", 2.6, 2.6), ("Landing", 6.6, 2.6), ("Master bathroom", 1.8, 6.1), ("Upper lobby", 5.4, 6.1),
        ("Bathroom", 7.9, 6.1), ("Bedroom 2", 2.3, 8.7), ("Bedroom 3", 6.8, 8.7),
    ],
}  # fmt: skip
STAIR = (7.70, 0.80, 8.70, 4.60)
STOREYS = [GROUND, FIRST]


def opening_box(storey, opening):
    """The opening as x1, y1, x2, y2, right through its wall."""
    _, _, wall_id, start, width, *_ = opening
    _, x1, y1, x2, y2 = next(wall for wall in storey["walls"] if wall[0] == wall_id)
    if x2 - x1 > y2 - y1:
        return start, y1, start + width, y2
    return x1, start, x2, start + width


# NOTE: STEP 1 - The drawings, the way an office would draw them


def draw_plans():
    for number, storey in enumerate(STOREYS):
        drawing = ezdxf.new("R2018", setup=True)
        drawing.units = ezdxf.units.MM
        for name, colour in (("A-WALL", 7), ("A-DOOR", 3), ("A-WINDOW", 5), ("A-STAIR", 8),
                             ("A-ROOM-NAME", 2), ("A-DIMS", 1), ("A-FURN", 9)):  # fmt: skip
            drawing.layers.add(name, color=colour)
        space = drawing.modelspace()
        solid = unary_union([box(*wall[1:]) for wall in storey["walls"]])
        cuts = unary_union([box(*opening_box(storey, opening)) for opening in storey["openings"]])
        for polygon in getattr(solid.difference(cuts), "geoms", [solid.difference(cuts)]):
            for ring in (polygon.exterior, *polygon.interiors):
                points = [(x * 1000, y * 1000) for x, y in ring.coords[:-1]]
                space.add_lwpolyline(points, close=True, dxfattribs={"layer": "A-WALL"})
        for opening in storey["openings"]:
            draw_opening(drawing, space, opening, opening_box(storey, opening))
        for name, x, y in storey["rooms"]:
            text = space.add_text(name.upper(), height=180, dxfattribs={"layer": "A-ROOM-NAME"})
            text.set_placement((x * 1000, y * 1000), align=ezdxf.enums.TextEntityAlignment.CENTER)
        if number == 0:
            draw_stair(space)
        space.add_linear_dim(base=(0, -900), p1=(0, 0), p2=(W * 1000, 0),
                             dxfattribs={"layer": "A-DIMS"}).render()  # fmt: skip
        space.add_linear_dim(base=(-900, 0), p1=(0, 0), p2=(0, D * 1000), angle=90,
                             dxfattribs={"layer": "A-DIMS"}).render()  # fmt: skip
        drawing.saveas(OUT / ("1_ground_floor.dxf" if number == 0 else "2_first_floor.dxf"))


def draw_opening(drawing, space, opening, rectangle):
    x1, y1, x2, y2 = (value * 1000 for value in rectangle)
    level = x2 - x1 > y2 - y1
    if opening[1] == "window":
        for part in (0, 0.5, 1):
            if level:
                line = (x1, y1 + (y2 - y1) * part), (x2, y1 + (y2 - y1) * part)
            else:
                line = (x1 + (x2 - x1) * part, y1), (x1 + (x2 - x1) * part, y2)
            space.add_line(*line, dxfattribs={"layer": "A-WINDOW"})
    if opening[1] == "door":
        width = (x2 - x1) if level else (y2 - y1)
        name = f"DOOR_{round(width)}"
        if name not in drawing.blocks:
            block = drawing.blocks.new(name)
            block.add_lwpolyline([(0, 0), (40, 0), (40, width), (0, width)], close=True)
            block.add_arc((0, 0), width, 0, 90)
        space.add_blockref(name, (x1, y2) if level else (x1, y1),
                           dxfattribs={"layer": "A-DOOR", "rotation": 0 if level else 90})  # fmt: skip


def draw_stair(space):
    x1, y1, x2, y2 = (value * 1000 for value in STAIR)
    look = {"layer": "A-STAIR"}
    space.add_lwpolyline([(x1, y1), (x2, y1), (x2, y2), (x1, y2)], close=True, dxfattribs=look)
    for y in np.linspace(y1, y2, 19)[1:-1]:
        space.add_line((x1, y), (x2, y), dxfattribs=look)
    space.add_text("UP", height=150, dxfattribs={"layer": "A-ROOM-NAME"}).set_placement(
        ((x1 + x2) / 2, y1 + 250), align=ezdxf.enums.TextEntityAlignment.CENTER
    )


# NOTE: STEP 2 - The same house as a building model


def model_building():
    import ifcopenshell.api as api
    import ifcopenshell.util.unit

    ifc = api.run("project.create_file", version="IFC4")
    project = api.run("root.create_entity", ifc, ifc_class="IfcProject", name="Test house")
    api.run("unit.assign_unit", ifc, length={"is_metric": True, "raw": "METERS"})
    whole = api.run("context.add_context", ifc, context_type="Model")
    body = api.run("context.add_context", ifc, context_type="Model", context_identifier="Body",
                   target_view="MODEL_VIEW", parent=whole)  # fmt: skip
    site = api.run("root.create_entity", ifc, ifc_class="IfcSite", name="Site")
    building = api.run("root.create_entity", ifc, ifc_class="IfcBuilding", name="Terrace A")
    api.run("aggregate.assign_object", ifc, products=[site], relating_object=project)
    api.run("aggregate.assign_object", ifc, products=[building], relating_object=site)

    def solid(ifc_class, name, storey, x1, y1, x2, y2, bottom, top):
        thing = api.run("root.create_entity", ifc, ifc_class=ifc_class, name=name)
        profile = ifc.create_entity(
            "IfcArbitraryClosedProfileDef", "AREA", None,
            ifc.createIfcPolyline([ifc.createIfcCartesianPoint((float(x), float(y)))
                                   for x, y in ((0, 0), (x2 - x1, 0), (x2 - x1, y2 - y1), (0, y2 - y1), (0, 0))]),
        )  # fmt: skip
        shape = ifc.createIfcExtrudedAreaSolid(
            profile,
            ifc.createIfcAxis2Placement3D(ifc.createIfcCartesianPoint((0.0, 0.0, 0.0)), None, None),
            ifc.createIfcDirection((0.0, 0.0, 1.0)), float(top - bottom),
        )  # fmt: skip
        picture = ifc.createIfcShapeRepresentation(body, "Body", "SweptSolid", [shape])
        api.run("geometry.assign_representation", ifc, product=thing, representation=picture)
        place = np.eye(4)
        place[:3, 3] = (x1, y1, bottom)
        api.run("geometry.edit_object_placement", ifc, product=thing, matrix=place)
        if ifc_class == "IfcSpace":
            api.run("aggregate.assign_object", ifc, products=[thing], relating_object=storey)
        elif ifc_class != "IfcOpeningElement":
            api.run("spatial.assign_container", ifc, products=[thing], relating_structure=storey)
        return thing

    for number, plan in enumerate(STOREYS):
        z = number * FLOOR_TO_FLOOR
        storey = api.run("root.create_entity", ifc, ifc_class="IfcBuildingStorey",
                         name="Ground floor" if number == 0 else "First floor")  # fmt: skip
        storey.Elevation = z
        api.run("aggregate.assign_object", ifc, products=[storey], relating_object=building)
        slab = solid("IfcSlab", f"Floor {number}", storey, 0, 0, W, D, z - 0.15, z)
        if number:
            hole = solid("IfcOpeningElement", "Stair hole", storey, *STAIR, z - 0.3, z + 0.1)
            api.run("feature.add_feature", ifc, feature=hole, element=slab)
        walls = {}
        for name, x1, y1, x2, y2 in plan["walls"]:
            walls[name] = solid("IfcWall", name, storey, x1, y1, x2, y2, z, z + CEILING)
        for opening in plan["openings"]:
            name, kind, wall_id, _, _, sill, head = opening
            x1, y1, x2, y2 = opening_box(plan, opening)
            # Walls overlap at corners, so an opening is cut from every wall that it passes.
            for wall_name, *corners in plan["walls"]:
                if box(*corners).intersection(box(x1, y1, x2, y2)).area > 1e-6:
                    hole = solid("IfcOpeningElement", f"{name} hole", storey, x1, y1, x2, y2, z + sill, z + head)
                    api.run("feature.add_feature", ifc, feature=hole, element=walls[wall_name])
                    if wall_name == wall_id and kind != "opening":
                        filling = solid("IfcDoor" if kind == "door" else "IfcWindow", name, storey,
                                        x1, y1, x2, y2, z + sill, z + head)  # fmt: skip
                        filling.OverallWidth = max(x2 - x1, y2 - y1)
                        filling.OverallHeight = head - sill
                        api.run("feature.add_filling", ifc, opening=hole, element=filling)
        solids = unary_union([box(*wall[1:]) for wall in plan["walls"]])
        for name, x, y in plan["rooms"]:
            room = next(piece for piece in box(0, 0, W, D).difference(solids).geoms
                        if piece.contains(box(x - 0.01, y - 0.01, x + 0.01, y + 0.01)))  # fmt: skip
            space = solid("IfcSpace", name, storey, *room.bounds, z, z + CEILING)
            space.LongName = name
        if number == 0:
            steps = 18
            x1, y1, x2, y2 = STAIR
            for step in range(steps):
                deep = (y2 - y1) / steps
                solid("IfcStairFlight", f"Step {step + 1}", storey, x1, y1 + step * deep, x2,
                      y1 + (step + 1) * deep, z, z + (step + 1) * FLOOR_TO_FLOOR / steps)  # fmt: skip
    top = len(STOREYS) * FLOOR_TO_FLOOR
    solid("IfcRoof", "Roof", storey, -0.3, -0.3, W + 0.3, D + 0.3, top - 0.15, top)
    ifc.write(str(OUT / "house.ifc"))


# NOTE: STEP 3 - The house as it was "built", and a scan of it

DEFECTS = [
    {"id": "moved_wall", "text": "Living room and hall wall is 35 mm too far east", "wall": "G-living-hall", "mm": 35},
    {"id": "narrow_door", "text": "Kitchen door G-D5 is 60 mm too narrow", "opening": "G-D5", "mm": -60},
    {"id": "high_sill", "text": "Living room window G-W2 sill is 80 mm too high", "opening": "G-W2", "mm": 80},
    {"id": "missing_opening", "text": "Dining to kitchen door G-D7 was blocked up", "opening": "G-D7"},
    {"id": "leaning_wall", "text": "North wall of Bedroom 2 leans 30 mm inwards at the top", "wall": "F-north", "mm": 30},
    {"id": "low_ceiling", "text": "Ceiling of Bedroom 3 is 40 mm too low", "room": "Bedroom 3", "mm": -40},
    {"id": "extra_pier", "text": "A 300 mm pier in the dining room is not in the design", "room": "Dining"},
]  # fmt: skip


def as_built_mesh(defects=True):
    """Boxes only, which is enough for a ray to hit the right place."""
    import trimesh

    parts = []

    def solid(x1, y1, z1, x2, y2, z2, lean=0.0):
        block = trimesh.creation.box(bounds=[(x1, y1, z1), (x2, y2, z2)])
        if lean:
            points = block.vertices.copy()
            points[:, 1] -= lean * (points[:, 2] - z1) / (z2 - z1)
            block.vertices = points
        parts.append(block)

    for number, plan in enumerate(STOREYS):
        z = number * FLOOR_TO_FLOOR
        for name, x1, y1, x2, y2 in plan["walls"]:
            shift = 0.035 if defects and name == "G-living-hall" else 0.0
            holes = []
            for opening in plan["openings"]:
                hole = list(opening_box(plan, opening))
                sill, head = opening[5], opening[6]
                if box(x1, y1, x2, y2).intersection(box(*hole)).area < 1e-6:
                    continue
                if defects and opening[0] == "G-D7":
                    continue
                if defects and opening[0] == "G-D5":
                    hole[2] -= 0.06
                if defects and opening[0] == "G-W2":
                    sill += 0.08
                level = x2 - x1 > y2 - y1
                holes.append((hole[0], hole[2], sill, head) if level else (hole[1], hole[3], sill, head))
            level = x2 - x1 > y2 - y1
            low, high = (x1, x2) if level else (y1, y2)
            spans = [(low, high)] if not (defects and name == "F-north") else [(low, 4.6), (4.6, high)]
            for a, b in spans:
                lean = 0.03 if defects and name == "F-north" and a == low else 0.0
                for u1, u2, w1, w2 in pieces(a, b, holes):
                    # A leaning wall is sheared as a whole, so each piece leans from its own height.
                    start = lean * w1 / CEILING
                    if level:
                        block = trimesh.creation.box(bounds=[(u1, y1, z + w1), (u2, y2, z + w2)])
                    else:
                        block = trimesh.creation.box(bounds=[(x1 + shift, u1, z + w1), (x2 + shift, u2, z + w2)])
                    if lean:
                        points = block.vertices.copy()
                        points[:, 1] -= start + lean * (points[:, 2] - z - w1) / CEILING
                        block.vertices = points
                    parts.append(block)
        top = z + CEILING
        for name, x, y in plan["rooms"]:
            pass
        stair = STAIR if number == 0 else None
        for x1, y1, x2, y2 in slab_pieces(stair):
            low = 0.04 if defects and number == 1 and x1 >= 4.6 and y1 >= 6.9 else 0.0
            solid(x1, y1, top - low, x2, y2, top + 0.15)
    solid(-0.3, -0.3, -0.15, W + 0.3, D + 0.3, 0)
    x1, y1, x2, y2 = STAIR
    for step in range(18):
        deep = (y2 - y1) / 18
        solid(x1, y1 + step * deep, 0, x2, y1 + (step + 1) * deep, (step + 1) * FLOOR_TO_FLOOR / 18)
    if defects:
        solid(0.225, 8.99, 0, 0.525, 9.29, CEILING)
    return trimesh.util.concatenate(parts)


def pieces(low, high, holes):
    """A wall's length and height cut into rectangles around its holes."""
    cuts = sorted({low, high, *[min(max(v, low), high) for hole in holes for v in hole[:2]]})
    for a, b in zip(cuts, cuts[1:], strict=False):
        if b - a < 1e-6:
            continue
        inside = sorted((h[2], h[3]) for h in holes if h[0] <= a + 1e-6 and h[1] >= b - 1e-6)
        z = 0.0
        for sill, head in inside:
            if sill > z:
                yield a, b, z, sill
            z = head
        if z < CEILING:
            yield a, b, z, CEILING


def slab_pieces(stair):
    if not stair:
        yield 0, 0, 4.675, D
        yield 4.675, 0, W, 6.95
        yield 4.675, 6.95, W, D
        return
    x1, y1, x2, y2 = stair
    yield from ((0, 0, x1, D), (x2, 0, W, D), (x1, 0, x2, y1), (x1, y2, x2, D))


def scan(path, defects=True, step_degrees=0.45, noise=0.003, seed=7):
    """
    A laser scanner stands in the middle of every room and outside each corner. The scan has its
    own direction and starting point, because a scanner does not know how the drawing lies.
    """
    import laspy
    import open3d

    mesh = as_built_mesh(defects)
    scene = open3d.t.geometry.RaycastingScene()
    scene.add_triangles(mesh.vertices.astype(np.float32), mesh.faces.astype(np.uint32))
    random = np.random.default_rng(seed)
    stands = [(x, y, number * FLOOR_TO_FLOOR + 1.45)
              for number, plan in enumerate(STOREYS) for _, x, y in plan["rooms"]]  # fmt: skip
    stands += [(-4, -4, 1.6), (W + 4, -4, 1.6), (W + 4, D + 4, 1.6), (-4, D + 4, 1.6)]
    turns = np.radians(np.arange(0, 360, step_degrees))
    lifts = np.radians(np.arange(-65, 90, step_degrees))
    turn, lift = (grid.ravel() for grid in np.meshgrid(turns, lifts))
    rays = np.stack([np.cos(lift) * np.cos(turn), np.cos(lift) * np.sin(turn), np.sin(lift)], 1)
    points = []
    for stand in stands:
        origin = np.broadcast_to(np.array(stand), rays.shape)
        answer = scene.cast_rays(open3d.core.Tensor(np.hstack([origin, rays]).astype(np.float32)))
        reach = answer["t_hit"].numpy()
        hit = np.isfinite(reach) & (reach < 25)
        reach = reach[hit] + random.normal(0, noise, hit.sum())
        points.append(origin[hit] + rays[hit] * reach[:, None])
    points = np.concatenate(points)
    turned = np.radians(37.0)
    spin = np.array([[np.cos(turned), -np.sin(turned)], [np.sin(turned), np.cos(turned)]])
    points[:, :2] = points[:, :2] @ spin.T
    points += np.array([412.3, -87.6, 21.4])
    header = laspy.LasHeader(point_format=3, version="1.4")
    header.offsets, header.scales = np.floor(points.min(0)), [0.0005] * 3
    cloud = laspy.LasData(header)
    cloud.x, cloud.y, cloud.z = points.T
    cloud.write(str(path))
    return len(points)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    draw_plans()
    model_building()
    print("scan as built:", scan(OUT / "site_scan.laz"), "points")
    (OUT / "defects.json").write_text(json.dumps(DEFECTS, indent=2) + "\n", encoding="utf-8")
