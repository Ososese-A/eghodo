"""
Finds where the scan lies in the drawing. A scanner has its own zero point and direction, so the
scan is first turned and moved until its walls fall on the walls of the model, and then pulled
into place to the millimetre.

Scanners level themselves, so up is always up. That leaves one turn and three moves to find.
"""

import numpy as np
import open3d

CELL = 0.1
SAMPLES = 0.05


class Fit_Error(Exception):
    pass


def fit(points, faces, pairs=None):
    """Returns the 4 by 4 matrix from scan to model, and how good the match is."""
    model = sample_faces(faces, SAMPLES)
    rough = cloud_of(points).voxel_down_sample(0.05)
    rough.estimate_normals(open3d.geometry.KDTreeSearchParamHybrid(radius=0.2, max_nn=30))
    starts = [from_pairs(pairs)] if pairs else find_starts(rough, model)

    # A coarse copy is enough to see which start is the right one.
    coarse, coarse_model = rough.voxel_down_sample(0.25), model.voxel_down_sample(0.1)
    tried = []
    for start in starts:
        close = pull(coarse, coarse_model, start, (0.5, 0.2))
        tried.append((share_covered(coarse, coarse_model, close), close))
    # Two starts may end in the same place, so the runner-up must be somewhere else to count.
    tried.sort(key=lambda option: -option[0])
    best, matrix = tried[0]
    if best < 0.35:
        raise Fit_Error(
            "The scan could not be matched to the drawing. Check that both are of the same house, "
            "or give three matching points."
        )
    rivals = [score for score, other in tried[1:] if np.abs(other - matrix).max() > 0.3]
    matrix = pull(rough.voxel_down_sample(0.1), model, matrix, (0.1, 0.04, 0.025))
    error = 1000 * spread(rough, model, matrix)
    unsure = bool(rivals and rivals[0] > best * 0.97)
    return matrix, {"covered": round(best, 3), "error_mm": round(error, 1), "unsure": unsure}


def cloud_of(points, normals=None):
    cloud = open3d.geometry.PointCloud(open3d.utility.Vector3dVector(np.asarray(points, float)))
    if normals is not None:
        cloud.normals = open3d.utility.Vector3dVector(np.asarray(normals, float))
    return cloud


def sample_faces(faces, gap):
    """Even points all over the model, each with the way its surface looks."""
    import shapely

    points, normals = [], []
    for face in faces:
        x1, y1, x2, y2 = face.polygon.bounds
        across = np.arange(x1 + min(gap, x2 - x1) / 2, x2, gap)
        up = np.arange(y1 + min(gap, y2 - y1) / 2, y2, gap)
        flat = np.stack(np.meshgrid(across, up), axis=-1).reshape(-1, 2)
        flat = flat[shapely.contains_xy(face.polygon, flat[:, 0], flat[:, 1])]
        points.append(face.to_world(flat))
        normals.append(np.broadcast_to(face.normal, (len(flat), 3)))
    return cloud_of(np.concatenate(points), np.concatenate(normals))


def find_starts(scan, model):
    scan_points, scan_normals = np.asarray(scan.points), np.asarray(scan.normals)
    points, normals = np.asarray(model.points), np.asarray(model.normals)
    lifts = best_shifts(
        scan_points[np.abs(scan_normals[:, 2]) > 0.95][:, 2], points[np.abs(normals[:, 2]) > 0.95][:, 2]
    )
    is_wall = np.abs(scan_normals[:, 2]) < 0.15
    walls = points[np.abs(normals[:, 2]) < 0.15][:, :2]
    starts = []
    for turn in best_turns(scan_normals[is_wall], normals[np.abs(normals[:, 2]) < 0.15]):
        spin = np.array([[np.cos(turn), -np.sin(turn)], [np.sin(turn), np.cos(turn)]])
        for score, move in best_moves(scan_points[is_wall][:, :2] @ spin.T, walls):
            for lift in lifts:
                matrix = np.eye(4)
                matrix[:2, :2], matrix[:2, 3], matrix[2, 3] = spin, move, lift
                starts.append((score, matrix))
    if not starts:
        raise Fit_Error("The scan shows too few walls to match it to the drawing.")
    starts.sort(key=lambda option: -option[0])
    return [matrix for _, matrix in starts[:16]]


def best_shifts(scan, model, step=0.05, most=3):
    """How far up or down the floors and ceilings of the scan must move to meet the model's."""
    if not len(scan) or not len(model):
        raise Fit_Error("The scan shows no floor or ceiling, so it cannot be matched.")
    low_a, low_b = scan.min(), model.min()
    a = np.histogram(scan, np.arange(low_a, scan.max() + 2 * step, step))[0].astype(float)
    b = np.histogram(model, np.arange(low_b, model.max() + 2 * step, step))[0].astype(float)
    a, b = np.sqrt(a), np.sqrt(b)
    match = np.correlate(b, a, "full")
    return [low_b - low_a + (peak - len(a) + 1) * step for peak in peaks(match, most, apart=round(0.5 / step))]


def best_turns(scan_normals, normals, most=4):
    """The walls of a house look mostly in a few directions. Match those directions."""

    def headings(ways):
        angle = np.degrees(np.arctan2(ways[:, 1], ways[:, 0])) % 180
        counts = np.histogram(angle, np.arange(0, 181))[0].astype(float)
        counts = counts + np.roll(counts, 1) + np.roll(counts, -1)
        return np.sqrt(counts / max(counts.sum(), 1))

    a, b = headings(scan_normals), headings(normals)
    match = np.array([(np.roll(a, turn) * b).sum() for turn in range(180)])
    turns = [turn for turn in peaks(match, most, apart=8, around=True) if match[turn] > match.max() * 0.6]
    return [np.radians(turn + half) for turn in turns for half in (0, 180)]


def best_moves(scan, walls, most=3):
    """Lay the two plans over each other in every position at once, which a Fourier transform does."""
    low_a, low_b = scan.min(0), walls.min(0)
    cell = max(CELL, max(np.ptp(scan, axis=0).max(), np.ptp(walls, axis=0).max()) / 1500)

    def plan(points, low):
        spots = np.floor((points - low) / cell).astype(int)
        size = spots.max(0) + 1
        return (
            np.minimum(np.bincount(spots[:, 0] * size[1] + spots[:, 1], minlength=size.prod()), 12).reshape(size) / 12
        )

    a, b = plan(scan, low_a), plan(walls, low_b)
    size = [a.shape[i] + b.shape[i] for i in range(2)]
    match = np.fft.irfft2(np.fft.rfft2(b, size) * np.conj(np.fft.rfft2(a, size)), size)
    match /= np.sqrt((a**2).sum() * (b**2).sum())
    moves = []
    for _ in range(most):
        row, column = np.unravel_index(np.argmax(match), match.shape)
        moves.append((match[row, column], low_b - low_a + cell * np.array([
            row - size[0] * (row >= b.shape[0]), column - size[1] * (column >= b.shape[1])])))  # fmt: skip
        rows, columns = (np.arange(at - 5, at + 6) % size[i] for i, at in enumerate((row, column)))
        match[np.ix_(rows, columns)] = -1
    return moves


def peaks(values, most, apart, around=False):
    values, found = np.array(values, dtype=float), []
    for _ in range(most):
        top = int(np.argmax(values))
        if not np.isfinite(values[top]):
            break
        found.append(top)
        near = np.arange(top - apart, top + apart + 1)
        values[near % len(values) if around else near[(near >= 0) & (near < len(values))]] = -np.inf
    return found


def from_pairs(pairs):
    """Three places that a person pointed out in both. Up stays up, so this is a turn and a move."""
    scan = np.array([pair["scan"] for pair in pairs], dtype=float)
    model = np.array([pair["model"] for pair in pairs], dtype=float)
    a, b = scan - scan.mean(0), model - model.mean(0)
    turn = np.arctan2((a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum(), (a[:, :2] * b[:, :2]).sum())
    matrix = np.eye(4)
    matrix[:2, :2] = [[np.cos(turn), -np.sin(turn)], [np.sin(turn), np.cos(turn)]]
    matrix[:3, 3] = model.mean(0) - matrix[:3, :3] @ scan.mean(0)
    return matrix


def pull(scan, model, matrix, reaches):
    """
    Move the scan closer in small steps. Points that stay far away, such as a wall that was built
    in the wrong place, hardly count, so a defect does not drag the rest of the house with it.
    """
    registration = open3d.pipelines.registration
    for reach in reaches:
        matrix = registration.registration_icp(
            scan, model, reach, matrix,
            registration.TransformationEstimationPointToPlane(registration.TukeyLoss(reach / 2)),
            registration.ICPConvergenceCriteria(max_iteration=40),
        ).transformation  # fmt: skip
    return np.array(matrix)


def distances(scan, model, matrix):
    moved = open3d.geometry.PointCloud(scan).transform(matrix)
    return np.asarray(model.compute_point_cloud_distance(moved)), np.asarray(moved.compute_point_cloud_distance(model))


def share_covered(scan, model, matrix):
    """
    How well the two overlap, from 0 to 1. Both ways count: the scan must lie on the model, and
    the model must be found in the scan.
    """
    from_model, from_scan = distances(scan, model, matrix)
    return float(np.sqrt((from_model < 0.12).mean() * (from_scan < 0.2).mean()))


def spread(scan, model, matrix):
    points = np.asarray(open3d.geometry.PointCloud(scan).transform(matrix).points)
    tree = open3d.geometry.KDTreeFlann(model)
    spots, normals = np.asarray(model.points), np.asarray(model.normals)
    chosen = points[:: max(1, len(points) // 4000)]
    near = np.array([tree.search_knn_vector_3d(point, 1)[1][0] for point in chosen])
    gaps = np.abs(((chosen - spots[near]) * normals[near]).sum(1))
    return float(np.median(gaps[gaps < 0.05])) if (gaps < 0.05).any() else 0.05
