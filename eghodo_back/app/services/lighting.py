"""
Works out the daylight once, when the building is made, and saves it as a picture that lies over
every surface. The phone then only shows the picture, so soft light and shadows cost it nothing.

Each point on a surface sends out rays. A ray that reaches the sky brings light in, and a ray that
hits another surface brings the light that this surface passes on.
"""

import io

import numpy as np
import shapely
from PIL import Image

from app.utils.face_action import triangulate

LARGEST = 2048
DENSITY = 10.0
RAYS = 64
BOUNCES = 4
SUN_WAY = np.array([-0.46, -0.62, 0.64]) / np.linalg.norm([-0.46, -0.62, 0.64])
SUN = np.array([3.0, 2.75, 2.35])
SKY = np.array([0.80, 0.95, 1.15])
LAMP = np.array([1.05, 0.93, 0.78])
SHADES = {
    "wall": (0.86, 0.85, 0.82), "outside": (0.84, 0.82, 0.78), "floor": (0.55, 0.49, 0.42),
    "ceiling": (0.90, 0.90, 0.89), "stair": (0.60, 0.52, 0.43), "roof": (0.36, 0.20, 0.23),
    "door": (0.42, 0.27, 0.18), "frame": (0.20, 0.17, 0.17), "ground": (0.40, 0.44, 0.33),
    "furniture": (0.55, 0.52, 0.48), "glass": (0.8, 0.85, 0.85),
}  # fmt: skip


def bake(faces, storeys):
    """Returns the light as a WebP picture, how bright its white is, and each face's place in it."""
    lit = [face for face in faces if face.kind != "glass"]
    places, size, density = pack(lit)
    texels = make_texels(lit, places, density)
    scene, owners = make_scene(lit)
    table = Table(lit, places, density, size)

    direct = sunlight(scene, texels) + lamplight(scene, texels, lit, storeys)
    hits, open_sky = trace(scene, owners, texels, table)
    shade = np.array([face.colour or SHADES[face.material] for face in lit], dtype=np.float32)
    albedo = shade[texels["face"]]
    # Which texel each hit landed on, as a position in the list of texels.
    where = np.full(size * size + 1, -1, dtype=np.int64)
    where[texels["cell"]] = np.arange(len(texels["cell"]))
    seen = where[hits]
    del hits
    sky = open_sky[:, None] * SKY.astype(np.float32)
    light = direct + sky
    for _ in range(BOUNCES):
        passed_on = np.vstack([light * albedo, np.zeros((1, 3), np.float32)])
        gathered = np.zeros_like(light)
        for ray in range(seen.shape[1]):
            gathered += passed_on[seen[:, ray]]
        light = direct + sky + gathered / seen.shape[1]
    picture, white = to_picture(light, texels, places, size)
    return picture, white, places, size, density


def pack(faces):
    """Give each face a rectangle in one square picture, tallest first, in rows."""
    density = DENSITY
    sizes = np.array([[x2 - x1, y2 - y1] for x1, y1, x2, y2 in (f.polygon.bounds for f in faces)])
    finer = np.array([0.25 if face.kind in {"ground", "roof"} else 1.0 for face in faces])
    while True:
        cells = np.ceil(sizes * density * finer[:, None]).astype(int) + 2
        for size in (256, 512, 1024, LARGEST):
            places = fit(cells, size)
            if places is not None:
                return places, size, density * finer
        density *= 0.8


def fit(cells, size):
    if cells.max() > size or (cells[:, 0] * cells[:, 1]).sum() > size * size:
        return None
    places = np.zeros((len(cells), 4), dtype=int)
    x = y = row = 0
    for index in np.argsort(-cells[:, 1], kind="stable"):
        width, height = cells[index]
        if x + width > size:
            x, y, row = 0, y + row, 0
        if y + height > size:
            return None
        places[index] = x, y, width, height
        x, row = x + width, max(row, height)
    return places


def make_texels(faces, places, density):
    """A point for every small square of light, a hair above its surface."""
    all_points, all_faces, all_cells, all_normals = [], [], [], []
    size = None
    for number, (face, (left, bottom, width, height)) in enumerate(zip(faces, places, strict=True)):
        x1, y1, x2, y2 = face.polygon.bounds
        across, up = np.meshgrid(np.arange(width), np.arange(height))
        flat = np.stack([x1 + (across.ravel() - 0.5) / density[number],
                         y1 + (up.ravel() - 0.5) / density[number]], axis=1)  # fmt: skip
        # Squares on the border look at the edge itself, so thin faces are never left dark.
        edge = min(0.004, (x2 - x1) / 4, (y2 - y1) / 4)
        flat = np.clip(flat, [x1 + edge, y1 + edge], [x2 - edge, y2 - edge])
        inside = shapely.contains_xy(face.polygon, flat[:, 0], flat[:, 1])
        if not inside.any():
            # A sliver thinner than one square still needs one honest value.
            nearest = np.array(face.polygon.representative_point().coords)
            inside[np.argmin(((flat - nearest) ** 2).sum(1))] = True
            flat[inside] = nearest
        world = face.to_world(flat[inside]) + face.normal * 0.012
        all_points.append(world)
        all_normals.append(np.broadcast_to(face.normal, world.shape))
        all_faces.append(np.full(len(world), number))
        all_cells.append(np.stack([left + across.ravel()[inside], bottom + up.ravel()[inside]], axis=1))
        size = max(size or 0, left + width, bottom + height)
    square = next(option for option in (256, 512, 1024, LARGEST) if option >= size)
    cells = np.concatenate(all_cells)
    return {
        "points": np.concatenate(all_points).astype(np.float32),
        "normals": np.concatenate(all_normals).astype(np.float32),
        "face": np.concatenate(all_faces),
        "cell": cells[:, 1] * square + cells[:, 0],
    }


def make_scene(faces):
    import open3d

    points, triangles, count = [], [], 0
    owner = []
    for number, face in enumerate(faces):
        flat, corners = triangulate(face.polygon)
        points.append(face.to_world(flat))
        triangles.append(corners + count)
        owner.append(np.full(len(corners), number))
        count += len(flat)
    scene = open3d.t.geometry.RaycastingScene()
    scene.add_triangles(np.concatenate(points).astype(np.float32), np.concatenate(triangles).astype(np.uint32))
    return scene, np.concatenate(owner)


class Table:
    """Finds the square of light that a ray landed on."""

    def __init__(self, faces, places, density, size):
        self.origin = np.array([face.origin for face in faces], dtype=np.float32)
        self.u = np.array([face.u for face in faces], dtype=np.float32)
        self.v = np.array([face.v for face in faces], dtype=np.float32)
        self.normal = np.array([face.normal for face in faces], dtype=np.float32)
        self.low = np.array([face.polygon.bounds[:2] for face in faces], dtype=np.float32)
        self.places, self.density, self.size = places, density.astype(np.float32), size

    def cells(self, owner, points):
        offset = points - self.origin[owner]
        x = np.einsum("ij,ij->i", offset, self.u[owner]) - self.low[owner, 0]
        y = np.einsum("ij,ij->i", offset, self.v[owner]) - self.low[owner, 1]
        left, bottom, width, height = self.places[owner].T
        across = np.clip(np.round(x * self.density[owner] + 0.5).astype(int), 1, width - 2)
        up = np.clip(np.round(y * self.density[owner] + 0.5).astype(int), 1, height - 2)
        return (bottom + up) * self.size + left + across


def cast(scene, points, ways, far=None):
    import open3d

    rays = open3d.core.Tensor(np.hstack([points, ways]).astype(np.float32))
    if far is not None:
        return scene.test_occlusions(rays, tnear=0.0, tfar=far).numpy()
    return scene.cast_rays(rays)


def sunlight(scene, texels):
    facing = np.clip(texels["normals"] @ SUN_WAY, 0, None).astype(np.float32)
    light = np.zeros((len(facing), 3), dtype=np.float32)
    faces_sun = np.flatnonzero(facing > 0)
    points = texels["points"][faces_sun]
    # Four slightly different suns make the edges of the shadows soft.
    random = np.random.default_rng(3)
    for _ in range(4):
        way = SUN_WAY + random.normal(0, 0.012, 3)
        ways = np.broadcast_to(way / np.linalg.norm(way), points.shape)
        free = ~cast(scene, points, ways, far=200.0)
        light[faces_sun] += (free * facing[faces_sun])[:, None] * (SUN / 4).astype(np.float32)
    return light


def lamplight(scene, texels, faces, storeys):
    """A soft ceiling lamp in every room, one for about every 14 square metres."""
    from app.readers.Reader_base import shape

    light = np.zeros((len(texels["points"]), 3), dtype=np.float32)
    rooms = np.array([face.room for face in faces])[texels["face"]]
    for storey in storeys:
        height = storey["elevation"] + storey["ceiling"] - 0.35
        for room in storey["rooms"]:
            members = np.flatnonzero(rooms == room["id"])
            if not len(members):
                continue
            polygon = shape(room["polygon"])
            x1, y1, x2, y2 = polygon.bounds
            count = max(1, round(room["area"] / 14))
            for index in range(count):
                part = (index + 0.5) / count
                spot = (x1 + (x2 - x1) * part, (y1 + y2) / 2) if x2 - x1 > y2 - y1 else (
                    (x1 + x2) / 2, y1 + (y2 - y1) * part)  # fmt: skip
                if not shapely.contains_xy(polygon, *spot):
                    spot = polygon.representative_point().coords[0]
                way = np.array([*spot, height], dtype=np.float32) - texels["points"][members]
                far = np.linalg.norm(way, axis=1)
                way /= far[:, None]
                facing = np.clip((way * texels["normals"][members]).sum(1), 0, 1)
                free = ~cast(scene, texels["points"][members], way * (far - 0.02)[:, None], far=1.0)
                strength = facing * free * 1.6 / (0.6 + far**2)
                light[members] += strength[:, None] * LAMP.astype(np.float32)
    return light


def trace(scene, owners, texels, table):
    """Send the same even spread of rays from every point, turned at random to hide patterns."""
    count = len(texels["points"])
    hits = np.full((count, RAYS), -1, dtype=np.int32)
    sky = np.zeros(count, dtype=np.float32)
    order = np.arange(RAYS)
    radius = np.sqrt((order + 0.5) / RAYS)
    golden = order * np.pi * (3 - np.sqrt(5))
    random = np.random.default_rng(11)
    step = 200_000
    for start in range(0, count, step):
        points = texels["points"][start : start + step]
        normal = texels["normals"][start : start + step]
        side = np.where(np.abs(normal[:, 2:3]) > 0.9, [[1.0, 0, 0]], [[0, 0, 1.0]]).astype(np.float32)
        a = np.cross(side, normal)
        a /= np.linalg.norm(a, axis=1, keepdims=True)
        b = np.cross(normal, a)
        turn = random.uniform(0, 2 * np.pi, len(points)).astype(np.float32)
        for ray in range(RAYS):
            angle = golden[ray] + turn
            x, y = radius[ray] * np.cos(angle), radius[ray] * np.sin(angle)
            up = np.sqrt(1 - radius[ray] ** 2)
            way = a * x[:, None] + b * y[:, None] + normal * up
            answer = cast(scene, points, way)
            reach = answer["t_hit"].numpy()
            hit = np.isfinite(reach)
            sky[start : start + step] += (~hit) * (np.clip(way[:, 2] + 0.25, 0, 1))
            index = np.flatnonzero(hit)
            owner = owners[answer["primitive_ids"].numpy()[index]]
            landed = points[index] + way[index] * reach[index, None]
            hits[start + index, ray] = table.cells(owner, landed)
    return hits, sky / RAYS


def to_picture(light, texels, places, size):
    """Smooth the grain inside each face, fill its border, and save it with a known white."""
    canvas = np.zeros((size * size, 3), dtype=np.float32)
    known = np.zeros(size * size, dtype=np.float32)
    canvas[texels["cell"]], known[texels["cell"]] = light, 1
    canvas, known = canvas.reshape(size, size, 3), known.reshape(size, size)
    for left, bottom, width, height in places:
        part = (slice(bottom, bottom + height), slice(left, left + width))
        colour, mask = canvas[part], known[part]
        smooth, weight = blur(colour * mask[..., None]), blur(mask[..., None])
        done = np.where(weight > 0, smooth / np.maximum(weight, 1e-6), 0)
        filled = mask[..., None] > 0
        for _ in range(3):
            around, weight = blur(done * filled), blur(filled.astype(np.float32))
            spread = np.where(weight > 0, around / np.maximum(weight, 1e-6), 0)
            done, filled = np.where(filled, done, spread), filled | (weight > 0)
        canvas[part] = done
    white = float(max(1.0, np.quantile(light, 0.998)))
    level = np.clip(canvas / white, 0, 1)
    level = np.where(level <= 0.0031308, level * 12.92, 1.055 * level ** (1 / 2.4) - 0.055)
    picture = io.BytesIO()
    Image.fromarray((level * 255 + 0.5).astype(np.uint8)).save(picture, "WEBP", quality=93, method=4)
    return picture.getvalue(), white


def blur(values):
    """A 3 by 3 blur that does not look past the edge."""
    padded = np.pad(values, ((1, 1), (1, 1), (0, 0)))
    rows = padded[:-2] + 2 * padded[1:-1] + padded[2:]
    return (rows[:, :-2] + 2 * rows[:, 1:-1] + rows[:, 2:]) / 16
