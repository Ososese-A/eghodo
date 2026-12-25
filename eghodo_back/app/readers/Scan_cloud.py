"""Reads a site scan (.laz, .las or .ply) of any size and keeps one point in every small cube."""

from pathlib import Path

import numpy as np

from app.readers.Reader_base import Reader_Error

CUBE = 0.01
CHUNK = 4_000_000
LONGEST = 2000.0
MOST_POINTS = 30_000_000


def read_scan(path):
    """Points in metres around their own middle, and how many there were in the file."""
    path = Path(path)
    try:
        chunks = las_chunks(path) if path.suffix.lower() in {".las", ".laz"} else ply_chunks(path)
        kept, start, total = [], None, 0
        for chunk in chunks:
            total += len(chunk)
            chunk = chunk[np.isfinite(chunk).all(1)]
            if not len(chunk):
                continue
            start = np.median(chunk, axis=0) if start is None else start
            kept.append(thin(chunk - start))
            if sum(map(len, kept)) > MOST_POINTS:
                kept = [thin(np.concatenate(kept))]
                if len(kept[0]) > MOST_POINTS:
                    raise Reader_Error("This scan is too large. Cut it to one house, then try again.")
    except Reader_Error:
        raise
    except Exception as error:
        raise Reader_Error(f"{path.name} is not a scan that can be read.") from error
    if not kept or total < 5000:
        raise Reader_Error("This scan has too few points to check a building.")
    points = thin(np.concatenate(kept))
    points = without_strays(points)
    if np.ptp(points, axis=0).max() > LONGEST:
        raise Reader_Error("This scan is not in metres. Export it again in metres.")
    return points, start, total


def las_chunks(path):
    import laspy

    with laspy.open(path) as file:
        for chunk in file.chunk_iterator(CHUNK):
            yield np.stack([chunk.x, chunk.y, chunk.z], axis=1).astype(np.float64)


def ply_chunks(path):
    import open3d

    yield np.asarray(open3d.io.read_point_cloud(str(path)).points)


def thin(points, cube=CUBE):
    """The first point in every cube. Cubes are numbered, so this is one sort and no search."""
    if not len(points):
        return points
    cells = np.floor(points / cube).astype(np.int64)
    cells -= cells.min(0)
    size = cells.max(0) + 1
    if float(size[0]) * float(size[1]) * float(size[2]) > 9e18:
        raise Reader_Error("This scan covers too large an area. Cut it to one house, then try again.")
    keys = (cells[:, 0] * size[1] + cells[:, 1]) * size[2] + cells[:, 2]
    return points[np.sort(np.unique(keys, return_index=True)[1])]


def without_strays(points):
    """A laser also returns a few points from birds, dust and far away trees."""
    low, high = np.quantile(points, [0.002, 0.998], axis=0)
    room = np.maximum((high - low) * 0.3, 2.0)
    return points[((points > low - room) & (points < high + room)).all(1)]
