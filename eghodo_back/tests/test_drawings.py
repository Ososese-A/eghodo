import json
import struct

import numpy as np
import pytest
from shapely import box, unary_union

from app.readers.DXF_plans import DXF_plans, wall_end_gaps
from app.readers.Reader_base import Reader_Error
from app.services import plans, scene_file


def test_drawing_gives_every_room_to_the_centimetre(dxf_plan, ifc_plan):
    for ours, other in zip(dxf_plan["storeys"], ifc_plan["storeys"], strict=True):
        assert {room["name"] for room in ours["rooms"]} == {room["name"] for room in other["rooms"]}
        for room in ours["rooms"]:
            same = next(item for item in other["rooms"] if item["name"] == room["name"])
            assert abs(room["length"] - same["length"]) < 0.02
            assert abs(room["width"] - same["width"]) < 0.02
        # A gap without a door in it has no mark in the IFC file.
        doors = [[o["kind"] for o in storey["openings"] if o["kind"] != "opening"] for storey in (ours, other)]
        assert sorted(doors[0]) == sorted(doors[1])


def test_a_file_that_is_no_drawing_says_so(tmp_path):
    (tmp_path / "x.dxf").write_text("hello")
    with pytest.raises(Reader_Error):
        DXF_plans().read([tmp_path / "x.dxf"])


@pytest.mark.parametrize("which", ["dxf_plan", "ifc_plan"])
def test_walkthrough_files_fit_together(which, request, tmp_path):
    plan = request.getfixturevalue(which)
    about = scene_file.make(plan, tmp_path / "out")
    raw = (tmp_path / "out" / "house.glb").read_bytes()
    assert raw[:4] == b"glTF" and struct.unpack("<I", raw[8:12])[0] == len(raw)
    size = struct.unpack("<I", raw[12:16])[0]
    model = json.loads(raw[20 : 20 + size])
    blob = raw[28 + size :]
    for mesh in model["meshes"]:
        part = mesh["primitives"][0]
        view = model["bufferViews"][model["accessors"][part["attributes"]["TEXCOORD_1"]]["bufferView"]]
        light = np.frombuffer(blob, "<f4", view["byteLength"] // 4, view["byteOffset"])
        assert light.min() >= 0 and light.max() <= 1
    # Small enough for a phone on 4G.
    assert sum(path.stat().st_size for path in (tmp_path / "out").iterdir()) < 6_000_000
    assert {view["name"] for view in about["views"]} >= {"Living room", "Kitchen", "Master bedroom"}
    assert all(storey["walk"] for storey in about["storeys"])


def test_people_can_change_names_and_heights_but_not_break_the_house(dxf_plan):
    ground = dxf_plan["storeys"][0]
    window = next(opening for opening in ground["openings"] if opening["kind"] == "window")
    change = {"storeys": [
        {"name": "Ground", "ceiling": 2.8, "floor_to_floor": 3.0, "rooms": [{"id": ground["rooms"][0]["id"], "name": "Study"}],
         "openings": [{"id": window["id"], "sill": 1.2, "head": 2.2}]},
        {},
    ]}  # fmt: skip
    plan, problems = plans.apply_changes(dxf_plan, change)
    assert not problems
    assert plan["storeys"][1]["elevation"] == 3.0
    assert plan["storeys"][0]["rooms"][0]["name"] == "Study"
    assert next(o for o in plan["storeys"][0]["openings"] if o["id"] == window["id"])["sill"] == 1.2
    assert dxf_plan["storeys"][0]["name"] != "Ground"

    change["storeys"][0]["openings"][0]["head"] = 2.9
    assert plans.apply_changes(dxf_plan, change)[1]
    assert plans.apply_changes(dxf_plan, {"storeys": "no"})[1]


def test_a_wall_that_is_only_touched_does_not_close_a_gap():
    beside = unary_union([box(0, 0, 3, 0.2), box(4, 0.2, 8, 0.4)])
    assert wall_end_gaps(beside) == []
    across = unary_union([box(0, 0, 3, 0.2), box(4, -2, 4.2, 2)])
    assert [round(gap.area, 3) for gap in wall_end_gaps(across)] == [0.2]
