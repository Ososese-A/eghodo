import pytest

from app.readers.Reader_base import Reader_Error
from app.readers.Scan_cloud import read_scan
from app.services import building, scan_check, scan_fit


def check(plan, path):
    points, _, _ = read_scan(path)
    faces = building.structure(building.build(plan))
    matrix, quality = scan_fit.fit(points, faces)
    defects, summary, _ = scan_check.check(points, faces, plan, matrix)
    return defects, summary, quality


def test_every_planted_defect_is_found_and_nothing_else(ifc_plan, samples):
    defects, summary, quality = check(ifc_plan, samples / "site_scan.laz")
    # What was built wrong in samples/make_house.py, and how far each measurement may be off.
    wanted = [
        ("wall_place", "Living room and Hall", 35, 3), ("opening_width", "Kitchen", 60, 12),
        ("opening_sill", "Living room", 80, 4), ("opening_blocked", "Kitchen", None, 0),
        ("wall_lean", "Bedroom 2", 30, 4), ("ceiling_place", "Bedroom 3", 40, 3), ("extra", "Dining", None, 0),
    ]  # fmt: skip
    assert len(defects) == len(wanted), [defect.text for defect in defects]
    for what, where, size, slack in wanted:
        found = next(defect for defect in defects if defect.what == what)
        assert where in found.text
        assert size is None or abs(found.mm - size) <= slack
    assert summary["scanned"] > 0.9 and quality["error_mm"] < 3 and not quality["unsure"]


def test_a_house_built_right_has_no_snags(ifc_plan, samples):
    defects, summary, _ = check(ifc_plan, samples / "clean_scan.laz")
    assert not defects, [defect.text for defect in defects]
    assert summary["within"] > 0.98


def test_matching_points_place_the_scan(ifc_plan, samples):
    points, start, _ = read_scan(samples / "site_scan.laz")
    faces = building.structure(building.build(ifc_plan))
    own, _ = scan_fit.fit(points, faces)
    back = [(own[:3, :3].T @ (corner - own[:3, 3])) for corner in ([0, 0, 0], [9, 0, 0], [0, 10.5, 3])]
    # A person clicks a few centimetres beside the real corner.
    pairs = [
        {"scan": list(spot + 0.04), "model": corner} for spot, corner in zip(back, ([0, 0, 0], [9, 0, 0], [0, 10.5, 3]))
    ]
    matrix, _ = scan_fit.fit(points, faces, pairs)
    assert abs(matrix - own).max() < 0.004


def test_a_file_that_is_no_scan_says_so(tmp_path):
    (tmp_path / "x.laz").write_bytes(b"hello")
    with pytest.raises(Reader_Error):
        read_scan(tmp_path / "x.laz")
