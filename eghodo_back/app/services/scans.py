"""What happens to a site scan: who pays, when it is checked, and how its problems become snags."""

import json

from flask import current_app

from app.extensions import mongo
from app.models import job, user
from app.models.house import houses
from app.models.order import is_paid
from app.models.scan import scans
from app.models.snag import snags
from app.readers.Scan_cloud import read_scan
from app.services import building, files, plans, scan_check, scan_fit, words
from app.utils.time_action import utcnow

ENDINGS = {".laz", ".las", ".ply"}


def submit(owner, scan):
    """The first scan of a company is free. After that a scan waits until it is paid for."""
    free = current_app.config["PRICE_SCAN"] <= 0 or user.take_free_scan(owner)
    if free or is_paid(owner, scan["_id"]):
        scan = scans.change(owner, scan["_id"], status="waiting", free=free)
        job.add(owner, "check_scan", scan["_id"])
        return scan
    return scans.change(owner, scan["_id"], status="needs_payment", free=False)


def start_paid(owner, scan_id):
    if scans.change(owner, scan_id, {"status": "needs_payment"}, status="waiting"):
        job.add(owner, "check_scan", scan_id)


def failed(owner, scan_id, error):
    """A scan that could not be checked costs nothing: the free one comes back, a paid one can be sent again."""
    scan = scans.change(owner, scan_id, status="failed", error=error)
    if scan and scan.get("free") and current_app.config["PRICE_SCAN"] > 0:
        user.give_back_free_scan(owner)


def check(scan, say):
    owner, house = scan["owner"], houses.find(scan["owner"], scan["house"])
    place = files.folder("scans", scan["_id"])

    say("Reading the drawing")
    plan = plans.ready_to_build(house)
    faces = building.structure(building.build(plan))
    say("Reading the scan")
    points, start, total = read_scan(place / scan["file"])
    say("Lining the scan up with the drawing")
    pairs = [{"scan": [a - b for a, b in zip(pair["scan"], start, strict=True)], "model": pair["model"]}
             for pair in scan.get("pairs") or []]  # fmt: skip
    matrix, quality = scan_fit.fit(points, faces, pairs or None)
    say("Measuring walls, floors, doors and windows")
    defects, summary, (heat, about) = scan_check.check(points, faces, plan, matrix, scan["tolerance_mm"])

    (place / "heat.bin").write_bytes(heat)
    (place / "heat.json").write_text(json.dumps(about), encoding="utf-8")
    keep_defects(owner, scan, plan, defects)
    names = {room["id"]: room["name"] for storey in plan["storeys"] for room in storey["rooms"]}
    summary["not_scanned"] = [names[room] for room in summary["not_scanned"] if room in names]
    scans.change(
        owner,
        scan["_id"],
        status="done",
        summary={**summary, **quality, "points": total},
        checked_at=utcnow(),
        error="",
    )


def keep_defects(owner, scan, plan, defects):
    """A second check of the same scan replaces the first one, but keeps what people worked on."""
    mongo.db.snags.delete_many({"owner": owner, "scan": scan["_id"], "touched": {"$ne": True}})
    kept = {snag["text"] for snag in snags.list(owner, scan=scan["_id"])}
    names = {room["id"]: room["name"] for storey in plan["storeys"] for room in storey["rooms"]}
    for defect in defects:
        record = defect.record()
        if record["text"] in kept:
            continue
        snags.add(
            owner, house=scan["house"], scan=scan["_id"], plot=scan["plot"], source="scan", status="open",
            room_name=names.get(record["room"], ""), assignee="", due="", photos=[], touched=False,
            history=[{"at": utcnow(), "who": "Eghodo", "text": "Found by the scan"}],
            **record, **words.plain_fix(record["what"]),
        )  # fmt: skip
