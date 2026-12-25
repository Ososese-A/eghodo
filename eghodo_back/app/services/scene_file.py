"""Writes what the browser needs: a GLB model, the light picture and a small description."""

import json
import struct

import numpy as np
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

from app.readers.Reader_base import rings, shape
from app.services import building, furniture, lighting
from app.utils.face_action import flat_faces, polygons_of, triangulate

ROOM_ORDER = ("living", "dining", "kitchen", "bed", "bath", "hall", "room", "store")
MOST_VIEWS = 9
EYE = 1.55


def make(plan, folder, furnished=True):
    """Build the whole walkthrough into a folder. Returns the description that the site also needs."""
    storeys = plan["storeys"]
    faces = building.build(plan)
    # Some models bring their own furniture.
    if furnished and not any(face.kind == "furniture" for face in faces):
        placed = furniture.furnish(storeys)
        building.name_rooms(placed, storeys)
        faces += placed
    x1, y1, x2, y2 = shape(storeys[0]["outline"]).bounds
    ground = box(x1 - 18, y1 - 18, x2 + 18, y2 + 18).difference(shape(storeys[0]["outline"]).buffer(-0.05))
    low = storeys[0]["elevation"] - 0.02
    faces += flat_faces(ground, low, kind="ground", material="ground", storey=0)

    picture, white, places, size, density = lighting.bake(faces, storeys)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "light.webp").write_bytes(picture)
    (folder / "house.glb").write_bytes(write_glb(faces, places, size, density))
    about = describe(plan, faces, white)
    (folder / "scene.json").write_text(json.dumps(about, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    return about


def describe(plan, faces, white):
    storeys = plan["storeys"]
    described = []
    for number, storey in enumerate(storeys):
        area = building.walking_area(storey, faces, number, storeys[number - 1] if number else None)
        described.append({
            "name": storey["name"], "elevation": storey["elevation"], "ceiling": storey["ceiling"],
            "walk": rings(area), "walls": rings(shape(storey["walls"]).simplify(0.01)),
            "rooms": [{key: room[key] for key in ("id", "name", "kind", "area", "length", "width", "polygon")}
                      for room in storey["rooms"]],
        })  # fmt: skip
    x1, y1, x2, y2 = shape(storeys[0]["outline"]).bounds
    top = storeys[-1]["elevation"] + storeys[-1]["floor_to_floor"]
    return {
        "white": white, "storeys": described, "bounds": [x1, y1, x2, y2, top],
        "views": room_views(described, faces), "eye": EYE,
    }  # fmt: skip


def room_views(storeys, faces):
    """The best place to stand in each main room, for the video and for jumping to a room."""
    views = []
    for number, storey in enumerate(storeys):
        walk = shape(storey["walk"]) if storey["walk"] else None
        if walk is None or walk.is_empty:
            continue
        screens = screens_in(faces, number, storey["elevation"])
        for room in storey["rooms"]:
            if room["kind"] == "outside" or room["area"] < 1.5:
                continue
            polygon = shape(room["polygon"])
            area = polygon.buffer(-0.3).intersection(walk)
            spot = best_spot(area if not area.is_empty else polygon.buffer(-0.2).intersection(walk), polygon, screens)
            if spot:
                views.append({"room": room["id"], "name": room["name"], "kind": room["kind"], "area": room["area"],
                              "storey": number, "from": spot[0], "to": spot[1]})  # fmt: skip
    return sorted(
        views, key=lambda view: (ROOM_ORDER.index(view["kind"]) if view["kind"] in ROOM_ORDER else 9, -view["area"])
    )


def screens_in(faces, number, floor):
    """Open door leaves and high furniture, seen from above. A visitor should not start right behind one."""
    lines = []
    for face in faces:
        if face.storey != number or abs(face.normal[2]) > 0.1:
            continue
        if face.kind == "furniture" or (face.kind == "fitting" and face.material == "door"):
            x1, _, x2, y2 = face.polygon.bounds
            if face.origin[2] + y2 > floor + 1.4:
                lines.append(LineString(face.to_world([[x1, 0], [x2, 0]])[:, :2]))
    return unary_union(lines)


def best_spot(area, polygon, screens):
    pieces = polygons_of(area)
    if not pieces:
        return None
    area = max(pieces, key=lambda piece: piece.area)
    x1, y1, x2, y2 = area.bounds
    middle = polygon.centroid
    if not polygon.contains(middle):
        middle = polygon.representative_point()
    blocked = unary_union([polygon.boundary, screens.intersection(polygon.buffer(0.05))])
    best = None
    for x in np.linspace(x1, x2, 14):
        for y in np.linspace(y1, y2, 14):
            spot = Point(x, y)
            if not area.buffer(1e-6).contains(spot) or spot.distance(middle) < 0.4:
                continue
            way = np.array([middle.x - x, middle.y - y])
            way /= np.hypot(*way)
            # How far the eye can travel through the room before it meets the other side.
            sight = LineString([(x, y), (x + way[0] * 12, y + way[1] * 12)])
            side = polygon.exterior.intersection(sight)
            reach = 12 if side.is_empty else spot.distance(side)
            diagonal = 1 - abs(abs(way[0]) - abs(way[1])) * 0.35
            # Look at both sides too, so that no door or wall fills half of the picture.
            open_sides = []
            for turn in (-0.5, -0.25, 0, 0.25, 0.5):
                aside = (way[0] * np.cos(turn) - way[1] * np.sin(turn), way[0] * np.sin(turn) + way[1] * np.cos(turn))
                hit = blocked.intersection(LineString([(x, y), (x + aside[0] * 2.5, y + aside[1] * 2.5)]))
                open_sides.append(2.5 if hit.is_empty else spot.distance(hit))
            score = min(reach, 9) * diagonal * (0.1 + np.mean(open_sides) / 2.5)
            if best is None or score > best[0]:
                best = score, (x, y), way, reach
    if best is None:
        return None
    _, spot, way, reach = best
    ahead = min(max(reach * 0.6, 1.0), 5)
    return [round(float(v), 3) for v in spot], [round(float(spot[i] + way[i] * ahead), 3) for i in range(2)]


def write_glb(faces, places, size, density):
    """One mesh for each storey, kind and material, with metres in uv0 and the light's place in uv1."""
    lit = 0
    groups = {}
    for face in faces:
        place = None
        if face.kind != "glass":
            place, scale = places[lit], density[lit]
            lit += 1
        points, triangles = triangulate(face.polygon)
        if not len(triangles):
            continue
        key = (face.storey, face.kind, face.material)
        group = groups.setdefault(key, {"p": [], "n": [], "a": [], "b": [], "c": [], "t": [], "count": 0})
        world = face.to_world(points)
        group["p"].append(world)
        group["n"].append(np.broadcast_to(face.normal, world.shape))
        # The pattern of a floor or wall runs on from one face to the next.
        group["a"].append(np.stack([world @ np.abs(face.u), world @ np.abs(face.v)], axis=1))
        if place is None:
            group["b"].append(np.zeros((len(points), 2)))
        else:
            x1, y1, _, _ = face.polygon.bounds
            group["b"].append(((points - [x1, y1]) * scale + 1.0 + place[:2]) / size)
        shade = face.colour or lighting.SHADES[face.material]
        group["c"].append(np.broadcast_to(shade, world.shape))
        group["t"].append(triangles + group["count"])
        group["count"] += len(points)
    return pack_glb(groups)


def pack_glb(groups):
    blob = bytearray()
    views, accessors, meshes, nodes, materials = [], [], [], [], []
    names = {}

    def add(values, kind, component, target, limits=False):
        data = values.tobytes()
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data), "target": target})
        blob.extend(data)
        blob.extend(b"\0" * (-len(blob) % 4))
        record = {"bufferView": len(views) - 1, "componentType": component, "count": len(values), "type": kind}
        if kind == "SCALAR":
            record["count"] = values.size
        if limits:
            record |= {"min": values.min(0).tolist(), "max": values.max(0).tolist()}
        accessors.append(record)
        return len(accessors) - 1

    for (storey, kind, material), group in sorted(groups.items()):
        if material not in names:
            names[material] = len(materials)
            shade = lighting.SHADES[material]
            look = {"name": material, "pbrMetallicRoughness": {
                "baseColorFactor": [*([1, 1, 1] if material == "furniture" else shade), 0.25 if material == "glass" else 1],
                "metallicFactor": 0, "roughnessFactor": 0.9}}  # fmt: skip
            materials.append(look | ({"alphaMode": "BLEND"} if material == "glass" else {}))
        joined = {key: np.concatenate(group[key]).astype(np.float32) for key in "pnabc"}
        # GLB has y up, so the building is turned as it is written.
        for key in "pn":
            joined[key] = joined[key][:, [0, 2, 1]] * np.array([1, 1, -1], dtype=np.float32)
        about = {"POSITION": add(joined["p"], "VEC3", 5126, 34962, True), "NORMAL": add(joined["n"], "VEC3", 5126, 34962),
                 "TEXCOORD_0": add(joined["a"], "VEC2", 5126, 34962), "TEXCOORD_1": add(joined["b"], "VEC2", 5126, 34962)}  # fmt: skip
        if material == "furniture":
            about["COLOR_0"] = add(joined["c"], "VEC3", 5126, 34962)
        triangles = np.concatenate(group["t"]).astype(np.uint32)
        meshes.append({"name": f"{storey}|{kind}|{material}", "primitives": [
            {"attributes": about, "indices": add(triangles.reshape(-1), "SCALAR", 5125, 34963), "material": names[material]}
        ]})  # fmt: skip
        nodes.append({"mesh": len(meshes) - 1, "name": meshes[-1]["name"]})
    document = {
        "asset": {"version": "2.0", "generator": "Eghodo"}, "scene": 0,
        "scenes": [{"nodes": list(range(len(nodes)))}], "nodes": nodes, "meshes": meshes, "materials": materials,
        "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(blob)}],
    }  # fmt: skip
    text = json.dumps(document, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    total = 12 + 8 + len(text) + 8 + len(blob)
    return b"".join([struct.pack("<4sII", b"glTF", 2, total), struct.pack("<I4s", len(text), b"JSON"), text,
                     struct.pack("<I4s", len(blob), b"BIN\0"), bytes(blob)])  # fmt: skip
