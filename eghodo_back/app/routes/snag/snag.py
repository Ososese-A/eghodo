from flask import Response, current_app, request
from flask_restful import Resource

from app.extensions import mongo
from app.models import job, link
from app.models.house import houses
from app.models.scan import scans
from app.models.snag import snags
from app.routes.common import data_response, error_response, invalid, json_body, logged_in, not_found, uploads
from app.services import report, snag_list
from app.utils.text_action import clean, clean_lines
from app.utils.time_action import utcnow


def chosen_snags(account, house_id):
    """All snags of a house, or only those of one scan."""
    scan_id = request.args.get("scan")
    return snag_list.in_order(account["_id"], house=house_id, **({"scan": scan_id} if scan_id else {}))


class House_Snags(Resource):
    @logged_in
    def get(self, account, house_id):
        return data_response([snag_list.show(snag) for snag in chosen_snags(account, house_id)])

    @logged_in
    def post(self, account, house_id):
        """A snag that someone saw on site. The AI sorts the note afterwards, if there is one."""
        house, body = houses.find(account["_id"], house_id), json_body()
        if not house:
            return not_found("house")
        note = clean_lines(body.get("note"), 600)
        if not note:
            return invalid(note="Say what is wrong.")
        plan, storey = house.get("plan"), body.get("storey")
        place = snag_list.read_place(plan, body.get("place"), storey)
        room = snag_list.room_at(plan, storey, place) if place else None
        about = {"kind": "finish", "severity": "minor", "trade": "other"}
        picked = {name: value for name, value in snag_list.read_changes(
            {name: body[name] for name in about if name in body})[0].items()}  # fmt: skip
        located = (
            {"storey": storey, "room": room["id"] if room else "", "room_name": room["name"] if room else ""}
            if place
            else {}
        )
        scan = scans.find(account["_id"], clean(body.get("scan"), 40)) if body.get("scan") else None
        sorting = account["ai"] != "off"
        snag = snags.add(
            account["_id"], house=house_id, scan=scan["_id"] if scan else None, plot=clean(body.get("plot"), 60), source="person",
            text=clean(note, 160), note=note, status="open", assignee="", due="", photos=[], steps=[], mm=None, place=place,
            touched=True, sorting=sorting, chosen=[*picked, *located],
            history=[{"at": utcnow(), "who": account["company"], "text": "Added"}],
            **{"storey": None, "room": "", "room_name": "", **about, **picked, **located},
        )  # fmt: skip
        if sorting:
            job.add(account["_id"], "sort_note", snag["_id"])
        return data_response(snag_list.show(snag), 201)


class Snag_Item(Resource):
    @logged_in
    def patch(self, account, snag_id):
        snag, body = snags.find(account["_id"], snag_id), json_body()
        if not snag:
            return not_found("snag")
        changes, fields = snag_list.read_changes(body)
        if fields:
            return invalid(**fields)
        changed = snag_list.change(snag, changes, account["company"], clean(body.get("comment"), 500))
        return data_response(snag_list.show(changed))

    @logged_in
    def delete(self, account, snag_id):
        gone = mongo.db.snags.delete_one({"_id": snag_id, "owner": account["_id"]}).deleted_count
        return data_response({"deleted": True}) if gone else not_found("snag")


class Snag_Photos(Resource):
    @logged_in
    def post(self, account, snag_id):
        snag = snags.find(account["_id"], snag_id)
        if not snag:
            return not_found("snag")
        sent = uploads(current_app.config["MOST_PHOTO_BYTES"], "photo")
        changed = snag_list.add_photo(snag, sent[0], account["company"]) if sent else None
        return (
            data_response(snag_list.show(changed), 201)
            if changed
            else invalid(photo="Choose a jpg or png photo. A snag can hold 12.")
        )


class House_Report(Resource):
    @logged_in
    def get(self, account, house_id, ending):
        house = houses.find(account["_id"], house_id)
        if not house or ending not in {"pdf", "csv"}:
            return not_found("report")
        found = chosen_snags(account, house_id)
        scan = scans.find(account["_id"], request.args.get("scan", "")) if request.args.get("scan") else None
        content = report.make_pdf(account, house, found, scan) if ending == "pdf" else report.make_csv(house, found)
        kind = "application/pdf" if ending == "pdf" else "text/csv; charset=utf-8"
        return Response(
            content, mimetype=kind, headers={"Content-Disposition": f'attachment; filename="snags.{ending}"'}
        )


class House_Links(Resource):
    @logged_in
    def post(self, account, house_id):
        """A link for one contractor. It shows only the snags that were given to that contractor."""
        assignee = clean(json_body().get("assignee"), 80)
        if not houses.find(account["_id"], house_id):
            return not_found("house")
        if (
            not mongo.db.snags.find_one({"owner": account["_id"], "house": house_id, "assignee": assignee})
            or not assignee
        ):
            return error_response("NO_SNAGS", "Give this person a snag first.", 409)
        found = link.make(account["_id"], house_id, assignee)
        return data_response(
            {"id": found["_id"], "url": f"{current_app.config['PUBLIC_URL']}/fix/{found['token']}"}, 201
        )

    @logged_in
    def delete(self, account, house_id):
        """Close every link of one contractor."""
        assignee = clean(json_body().get("assignee"), 80)
        where = {"owner": account["_id"], "house": house_id, "assignee": assignee}
        mongo.db.links.update_many(where, {"$set": {"open": False}})
        return data_response({"closed": True})


def register_routes(api):
    api.add_resource(House_Snags, "/api/houses/<string:house_id>/snags")
    api.add_resource(House_Report, "/api/houses/<string:house_id>/report.<string:ending>")
    api.add_resource(House_Links, "/api/houses/<string:house_id>/links")
    api.add_resource(Snag_Item, "/api/snags/<string:snag_id>")
    api.add_resource(Snag_Photos, "/api/snags/<string:snag_id>/photos")
