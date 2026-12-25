"""What people without a login can reach: buyers with a walkthrough link and contractors with a fix link."""

from flask import current_app, request
from flask_restful import Resource

from app.models import house as house_model
from app.models import link, user
from app.models.house import houses
from app.models.lead import leads
from app.models.project import projects
from app.models.snag import snags
from app.routes.common import data_response, error_response, invalid, json_body, not_found, uploads
from app.services import auth, emails, files, snag_list
from app.utils.text_action import clean, clean_email, clean_lines, clean_phone
from app.utils.time_action import utcnow

HOUR = 3600


class Public_House(Resource):
    def get(self, token):
        house = house_model.find_public(token)
        if not house:
            return not_found("walkthrough")
        house_model.count_visit(house["_id"])
        owner = user.find(house["owner"])
        project = projects.find(house["owner"], house["project"]) or {}
        return data_response({
            "name": house["name"], "about": house.get("about"), "company": owner["company"], "phone": owner["phone"],
            "estate": project.get("name", ""), "place": project.get("place", ""), "walkthrough": files.walkthrough(house),
            "video": files.address(files.root() / house["video"]) if house.get("video") else None,
            "storeys": [
                {"name": storey["name"], "outline": storey["outline"], "walls": storey["walls"], "rooms": [
                    {key: room[key] for key in ("id", "name", "area", "length", "width", "polygon")} for room in storey["rooms"]]}
                for storey in house["plan"]["storeys"]
            ],
        })  # fmt: skip


class Public_Lead(Resource):
    def post(self, token):
        """Someone wants to be called back. The developer hears about it by email within a minute."""
        house = house_model.find_public(token)
        if not house:
            return not_found("walkthrough")
        if auth.too_many("lead", request.remote_addr, 10, HOUR) or auth.too_many("lead_house", house["_id"], 200, HOUR):
            return error_response("TOO_MANY", "Too many messages. Try again in an hour.", 429)
        body = json_body()
        name, email, phone = clean(body.get("name"), 80), clean_email(body.get("email")), clean_phone(body.get("phone"))
        fields = {}
        if not name:
            fields["name"] = "Enter your name."
        if not email and not phone:
            fields["phone"] = "Enter a phone number or an email address."
        if clean(body.get("email")) and not email:
            fields["email"] = "This email address is not complete."
        if clean(body.get("phone")) and not phone:
            fields["phone"] = "Enter the number with its country code."
        if body.get("agreed") is not True:
            fields["agreed"] = "Tick the box so that the developer may contact you."
        if fields:
            return invalid(**fields)
        lead = leads.add(
            house["owner"], house=house["_id"], name=name, email=email, phone=phone,
            message=clean_lines(body.get("message"), 1000), agreed_at=utcnow(),
        )  # fmt: skip
        owner = user.find(house["owner"])
        text = (
            f"{name} walked through {house['name']} and wants to hear from you.\n\n"
            f"Phone: {phone or 'not given'}\nEmail: {email or 'not given'}\n\n{lead['message']}".strip()
            + f"\n\nAll of them: {current_app.config['PUBLIC_URL']}/people"
        )
        emails.queue(owner["_id"], owner["email"], f"{name} is interested in {house['name']}", text, lead=lead["_id"])
        return data_response({"sent": True}, 201)


def snags_of(found):
    return [snag for snag in snag_list.in_order(found["owner"], house=found["house"], assignee=found["assignee"])]


def show_for_contractor(snag):
    shown = snag_list.show(snag)
    return {key: shown[key] for key in ("id", "text", "note", "severity", "mm", "storey", "room_name", "place", "status", "due",
                                        "steps", "plot", "photos")}  # fmt: skip


class Public_Fix_List(Resource):
    def get(self, token):
        found = link.find_open(token)
        house = houses.find(found["owner"], found["house"]) if found else None
        if not house:
            return not_found("list")
        storeys = (house.get("plan") or {}).get("storeys", [])
        return data_response({
            "house": house["name"], "company": user.find(found["owner"])["company"], "assignee": found["assignee"],
            "storeys": [{"name": storey["name"], "outline": storey["outline"], "walls": storey["walls"],
                         "rooms": [{key: room[key] for key in ("id", "name", "polygon", "length", "width")} for room in storey["rooms"]]}
                        for storey in storeys],
            "snags": [show_for_contractor(snag) for snag in snags_of(found)],
        })  # fmt: skip


def find_snag(token, snag_id):
    found = link.find_open(token)
    snag = snags.find(found["owner"], snag_id) if found else None
    good = snag and snag["house"] == found["house"] and snag["assignee"] == found["assignee"]
    return (found, snag) if good else (found, None)


class Public_Fix(Resource):
    def post(self, token, snag_id):
        """The contractor says it is fixed. Only the developer can accept it."""
        found, snag = find_snag(token, snag_id)
        if not snag:
            return not_found("snag")
        if snag["status"] == "accepted":
            return error_response("ACCEPTED", "This one is already accepted.", 409)
        body = json_body()
        changes = {"status": "fixed"} if body.get("fixed") is True else {}
        changed = snag_list.change(snag, changes, found["assignee"], clean(body.get("comment"), 500))
        return data_response(show_for_contractor(changed))


class Public_Fix_Photo(Resource):
    def post(self, token, snag_id):
        found, snag = find_snag(token, snag_id)
        if not snag:
            return not_found("snag")
        sent = uploads(current_app.config["MOST_PHOTO_BYTES"], "photo")
        changed = snag_list.add_photo(snag, sent[0], found["assignee"]) if sent else None
        return (
            data_response(show_for_contractor(changed), 201) if changed else invalid(photo="Choose a jpg or png photo.")
        )


def register_routes(api):
    api.add_resource(Public_House, "/api/public/houses/<string:token>")
    api.add_resource(Public_Lead, "/api/public/houses/<string:token>/leads")
    api.add_resource(Public_Fix_List, "/api/public/fixes/<string:token>")
    api.add_resource(Public_Fix, "/api/public/fixes/<string:token>/<string:snag_id>")
    api.add_resource(Public_Fix_Photo, "/api/public/fixes/<string:token>/<string:snag_id>/photos")
