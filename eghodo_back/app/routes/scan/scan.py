import json
import shutil

from flask import current_app, request
from flask_restful import Resource

from app.extensions import mongo
from app.models import job
from app.models.house import houses
from app.models.scan import scans
from app.routes.common import as_text, data_response, error_response, invalid, logged_in, not_found, uploads
from app.services import files
from app.services import scans as scan_work
from app.utils.text_action import clean

SPARE_BYTES = 2_000_000_000


def show(scan):
    place = files.root() / "scans" / scan["_id"]
    done = scan["status"] == "done"
    return {
        "id": scan["_id"], "house": scan["house"], "plot": scan["plot"], "name": scan["name"], "status": scan["status"],
        "error": scan.get("error", ""), "step": "" if done else job.step_of(scan["_id"]), "free": scan.get("free", False),
        "tolerance_mm": scan["tolerance_mm"], "summary": scan.get("summary"), "created_at": as_text(scan["created_at"]),
        "price": current_app.config["PRICE_SCAN"],
        "heat": files.address(place / "heat.bin") if done else None,
        "heat_about": files.address(place / "heat.json") if done else None,
    }  # fmt: skip


def read_pairs(text):
    """Matching points, for a scan that does not find its own place. Returns None when they are wrong."""
    if not text:
        return []
    try:
        pairs = [
            {side: [float(value) for value in pair[side]] for side in ("scan", "model")} for pair in json.loads(text)
        ]
    except (ValueError, TypeError, KeyError):
        return None
    numbers = [value for pair in pairs for side in pair.values() for value in side]
    good = 2 <= len(pairs) <= 10 and all(len(side) == 3 for pair in pairs for side in pair.values())
    return pairs if good and all(abs(value) < 1e8 for value in numbers) else None


class House_Scans(Resource):
    @logged_in
    def get(self, account, house_id):
        return data_response([show(scan) for scan in scans.list(account["_id"], house=house_id)])

    @logged_in
    def post(self, account, house_id):
        """Upload one site scan. It is checked against the drawing of this house."""
        house = houses.find(account["_id"], house_id)
        if not house:
            return not_found("house")
        if not house.get("plan") or house["status"] in {"empty", "reading"}:
            return error_response("NO_PLAN", "Add the drawing of this house first.", 409)
        if shutil.disk_usage(files.folder("scans")).free < (request.content_length or 0) * 2 + SPARE_BYTES:
            return error_response("DISK_FULL", "There is not enough free space for this scan.", 507)
        sent = uploads(current_app.config["MOST_SCAN_BYTES"], "scan")
        tolerance = request.form.get("tolerance_mm", str(account["tolerance_mm"]))
        if not tolerance.isdigit() or not 3 <= int(tolerance) <= 100:
            return invalid(tolerance_mm="Choose between 3 and 100 mm.")
        pairs = read_pairs(request.form.get("pairs"))
        if pairs is None:
            return invalid(pairs="Give at least 2 points, each with x, y and z in both.")
        scan = scans.add(
            account["_id"], house=house_id, plot=clean(request.form.get("plot"), 60), tolerance_mm=int(tolerance),
            name=clean(sent[0].filename, 120) if sent else "", status="uploading", pairs=pairs,
        )  # fmt: skip
        path = files.save_upload(sent[0], files.folder("scans", scan["_id"]), scan_work.ENDINGS) if sent else None
        if not path:
            mongo.db.scans.delete_one({"_id": scan["_id"]})
            files.remove("scans", scan["_id"])
            return invalid(scan="Choose a .laz, .las or .ply file.")
        scans.change(account["_id"], scan["_id"], file=path.name)
        return data_response(show(scan_work.submit(account["_id"], scan)), 202)


class Scan_Item(Resource):
    @logged_in
    def get(self, account, scan_id):
        scan = scans.find(account["_id"], scan_id)
        return data_response(show(scan)) if scan else not_found("scan")

    @logged_in
    def delete(self, account, scan_id):
        scan = scans.find(account["_id"], scan_id)
        if not scan:
            return not_found("scan")
        if scan["status"] in {"waiting", "working"}:
            return error_response("BUSY", "Wait until this scan is checked.", 409)
        mongo.db.snags.delete_many({"owner": account["_id"], "scan": scan_id})
        mongo.db.scans.delete_one({"_id": scan_id, "owner": account["_id"]})
        files.remove("scans", scan_id)
        return data_response({"deleted": True})


class Scan_Again(Resource):
    @logged_in
    def post(self, account, scan_id):
        """Check the same scan again, for example with matching points. This is not paid for twice."""
        scan = scans.find(account["_id"], scan_id)
        if not scan:
            return not_found("scan")
        if scan["status"] not in {"done", "failed"}:
            return error_response("BUSY", "Wait until this scan is checked.", 409)
        body = request.get_json(silent=True) or {}
        pairs = read_pairs(json.dumps(body["pairs"])) if body.get("pairs") else scan.get("pairs", [])
        if pairs is None:
            return invalid(pairs="Give at least 2 points, each with x, y and z in both.")
        tolerance = body.get("tolerance_mm", scan["tolerance_mm"])
        if not isinstance(tolerance, int) or not 3 <= tolerance <= 100:
            return invalid(tolerance_mm="Choose between 3 and 100 mm.")
        scan = scans.change(account["_id"], scan_id, pairs=pairs, tolerance_mm=tolerance)
        if scan["status"] == "failed":
            return data_response(show(scan_work.submit(account["_id"], scan)), 202)
        scan = scans.change(account["_id"], scan_id, status="waiting")
        job.add(account["_id"], "check_scan", scan_id)
        return data_response(show(scan), 202)


def register_routes(api):
    api.add_resource(House_Scans, "/api/houses/<string:house_id>/scans")
    api.add_resource(Scan_Item, "/api/scans/<string:scan_id>")
    api.add_resource(Scan_Again, "/api/scans/<string:scan_id>/again")
