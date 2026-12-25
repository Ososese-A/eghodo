from pathlib import Path

from flask import current_app, request
from flask_restful import Resource

from app.extensions import mongo
from app.models import house as house_model
from app.models import job
from app.models.film import films
from app.models.house import houses
from app.models.lead import leads
from app.models.order import is_paid
from app.models.project import projects
from app.routes.common import (
    as_text,
    data_response,
    error_response,
    invalid,
    json_body,
    logged_in,
    not_found,
    uploads,
)
from app.services import files, plans
from app.services.films import MOVES
from app.utils.text_action import clean, clean_lines

BUSY = {"reading", "building"}


def show(account, house):
    """Everything about one house type that its page needs."""
    paid = current_app.config["PRICE_WALKTHROUGH"] <= 0 or is_paid(account["_id"], house["_id"])
    video = house.get("video")
    return {
        "id": house["_id"], "project": house["project"], "name": house["name"], "status": house["status"],
        "error": house.get("error", ""), "step": job.step_of(house["_id"]),
        "drawings": [drawing["name"] for drawing in house["drawings"]],
        "plan": house.get("plan"), "furnished": house["furnished"], "about": house.get("about"),
        "writing": house.get("writing", False), "writing_error": house.get("writing_error", ""),
        "walkthrough": files.walkthrough(house), "public": house["public"], "token": house.get("token"),
        "paid": paid, "price": current_app.config["PRICE_WALKTHROUGH"], "visits": house.get("visits", 0),
        "video": files.address(files.root() / video) if video else None,
        "created_at": as_text(house["created_at"]),
    }  # fmt: skip


class House_List(Resource):
    @logged_in
    def post(self, account):
        body = json_body()
        name = clean(body.get("name"), 80)
        project = projects.find(account["_id"], clean(body.get("project"), 40))
        if not name:
            return invalid(name="Enter a name, such as 3 bedroom terrace.")
        if not project:
            return not_found("estate")
        house = houses.add(
            account["_id"], project=project["_id"], name=name, status="empty", drawings=[], furnished=True, public=False,
        )  # fmt: skip
        return data_response(show(account, house), 201)


class House_Item(Resource):
    @logged_in
    def get(self, account, house_id):
        house = houses.find(account["_id"], house_id)
        return data_response(show(account, house)) if house else not_found("house")

    @logged_in
    def patch(self, account, house_id):
        """The name, the text for buyers, and whether the public page is open."""
        house, body = houses.find(account["_id"], house_id), json_body()
        if not house:
            return not_found("house")
        changes = {}
        if "name" in body:
            changes["name"] = clean(body["name"], 80)
            if not changes["name"]:
                return invalid(name="Enter a name, such as 3 bedroom terrace.")
        if isinstance(body.get("about"), dict):
            changes["about"] = {
                "headline": clean(body["about"].get("headline"), 90),
                "text": clean_lines(body["about"].get("text"), 1500),
            }
        if body.get("public") is False:
            changes["public"] = False
        return data_response(show(account, houses.change(account["_id"], house_id, **changes) if changes else house))

    @logged_in
    def delete(self, account, house_id):
        house = houses.find(account["_id"], house_id)
        if not house:
            return not_found("house")
        if is_paid(account["_id"], house_id) and house["public"]:
            return error_response("PUBLIC", "Buyers can still open this house. Close its public page first.", 409)
        where = {"owner": account["_id"], "house": house_id}
        for scan in mongo.db.scans.find(where):
            files.remove("scans", scan["_id"])
        for film in mongo.db.films.find(where):
            files.remove("films", film["_id"])
        for name in ("scans", "snags", "leads", "links", "films"):
            mongo.db[name].delete_many(where)
        mongo.db.houses.delete_one({"_id": house_id, "owner": account["_id"]})
        files.remove("houses", house_id)
        return data_response({"deleted": True})


class House_Drawings(Resource):
    @logged_in
    def post(self, account, house_id):
        """All floors at once, lowest floor first. New drawings take the place of the old ones."""
        house = houses.find(account["_id"], house_id)
        if not house:
            return not_found("house")
        if house["status"] in BUSY:
            return error_response("BUSY", "Wait until the current work is done.", 409)
        sent = uploads(current_app.config["MOST_DRAWING_BYTES"])
        endings = {Path(upload.filename).suffix.lower() for upload in sent}
        if ".dwg" in endings:
            return invalid(files="DWG files cannot be read. In AutoCAD choose Save As, then DXF.")
        if not sent or not endings <= plans.ENDINGS:
            return invalid(files="Choose DXF or IFC files.")
        if ".ifc" in endings and len(sent) > 1:
            return invalid(files="An IFC file holds the whole house, so choose just that one file.")
        if len(sent) > 8:
            return invalid(files="Choose at most 8 floors.")
        files.remove("houses", house_id, "drawings")
        place = files.folder("houses", house_id, "drawings")
        drawings = [{"name": clean(upload.filename, 120), "file": files.save_upload(upload, place, plans.ENDINGS).name}
                    for upload in sent]  # fmt: skip
        house = houses.change(account["_id"], house_id, drawings=drawings, status="reading", error="")
        job.add(account["_id"], "read_drawings", house_id)
        return data_response(show(account, house), 202)


class House_Plan(Resource):
    @logged_in
    def put(self, account, house_id):
        """The developer says the plan is right, which starts the build."""
        house, body = houses.find(account["_id"], house_id), json_body()
        if not house or not house.get("plan"):
            return not_found("house")
        if house["status"] in BUSY:
            return error_response("BUSY", "Wait until the current work is done.", 409)
        plan, problems = plans.apply_changes(house["plan"], body)
        if problems:
            return error_response("INVALID", " ".join(problems[:3]), 422)
        house = houses.change(
            account["_id"], house_id, plan=plan, furnished=body.get("furnished") is not False, status="building", error="",
        )  # fmt: skip
        job.add(account["_id"], "build_house", house_id)
        return data_response(show(account, house), 202)


class House_Text(Resource):
    @logged_in
    def post(self, account, house_id):
        house = houses.find(account["_id"], house_id)
        if not house or not house.get("plan"):
            return not_found("house")
        if account["ai"] == "off":
            return error_response("AI_OFF", "Choose an AI in Settings first.", 409)
        house = houses.change(account["_id"], house_id, writing=True, writing_error="")
        job.add(account["_id"], "write_about", house_id)
        return data_response(show(account, house), 202)


class House_Publish(Resource):
    @logged_in
    def post(self, account, house_id):
        house = houses.find(account["_id"], house_id)
        if not house:
            return not_found("house")
        if not house.get("version"):
            return error_response("NOT_READY", "Build the walkthrough first.", 409)
        if current_app.config["PRICE_WALKTHROUGH"] > 0 and not is_paid(account["_id"], house_id):
            return error_response("NOT_PAID", "Pay for this walkthrough first.", 402)
        return data_response(show(account, house_model.publish(account["_id"], house_id)))


class House_Video(Resource):
    @logged_in
    def post(self, account, house_id):
        house = houses.find(account["_id"], house_id)
        if not house or not house.get("version"):
            return not_found("house")
        sent = uploads(current_app.config["MOST_VIDEO_BYTES"], "video")
        path = (
            files.save_upload(sent[0], files.folder("houses", house_id, house["version"]), {".mp4", ".webm"})
            if sent
            else None
        )
        if not path:
            return invalid(video="Send an mp4 or webm film.")
        if house.get("video"):
            (files.root() / house["video"]).unlink(missing_ok=True)
        house = houses.change(account["_id"], house_id, video=path.relative_to(files.root()).as_posix())
        return data_response(show(account, house), 201)


def show_film(film):
    done = film["status"] == "done"
    return {
        "id": film["_id"], "status": film["status"], "error": film.get("error", ""), "move": film["move"],
        "step": "" if done else job.step_of(film["_id"]), "created_at": as_text(film["created_at"]),
        "url": files.address(files.root() / "films" / film["_id"] / film["file"]) if done else None,
    }  # fmt: skip


class House_Films(Resource):
    @logged_in
    def get(self, account, house_id):
        return data_response([show_film(film) for film in films.list(account["_id"], house=house_id)])

    @logged_in
    def post(self, account, house_id):
        """Make a mood film from one picture of the walkthrough."""
        house = houses.find(account["_id"], house_id)
        if not house:
            return not_found("house")
        sent = uploads(current_app.config["MOST_PHOTO_BYTES"], "picture")
        move = request.form.get("move")
        if not sent or move not in MOVES:
            return invalid(picture="Send a picture and choose how the camera moves.")
        film = films.add(account["_id"], house=house_id, move=move, status="waiting", picture="")
        path = files.save_upload(sent[0], files.folder("films", film["_id"]), {".jpg"})
        if not path:
            mongo.db.films.delete_one({"_id": film["_id"]})
            return invalid(picture="The picture must be a jpg.")
        film = films.change(account["_id"], film["_id"], picture=path.name)
        job.add(account["_id"], "make_film", film["_id"])
        return data_response(show_film(film), 202)


class Lead_List(Resource):
    @logged_in
    def get(self, account):
        names = {house["_id"]: house["name"] for house in houses.list(account["_id"])}
        return data_response([
            {"id": lead["_id"], "name": lead["name"], "phone": lead["phone"], "email": lead["email"],
             "message": lead["message"], "house": names.get(lead["house"], ""), "created_at": as_text(lead["created_at"])}
            for lead in leads.list(account["_id"])
        ])  # fmt: skip


class Lead_Item(Resource):
    @logged_in
    def delete(self, account, lead_id):
        """People may ask to be forgotten, so the email that told about them goes as well."""
        gone = mongo.db.leads.delete_one({"_id": lead_id, "owner": account["_id"]}).deleted_count
        if gone:
            mongo.db.emails.delete_many({"owner": account["_id"], "lead": lead_id})
        return data_response({"deleted": True}) if gone else not_found("person")


def register_routes(api):
    api.add_resource(House_List, "/api/houses")
    api.add_resource(House_Item, "/api/houses/<string:house_id>")
    api.add_resource(House_Drawings, "/api/houses/<string:house_id>/drawings")
    api.add_resource(House_Plan, "/api/houses/<string:house_id>/plan")
    api.add_resource(House_Text, "/api/houses/<string:house_id>/text")
    api.add_resource(House_Publish, "/api/houses/<string:house_id>/publish")
    api.add_resource(House_Video, "/api/houses/<string:house_id>/video")
    api.add_resource(House_Films, "/api/houses/<string:house_id>/films")
    api.add_resource(Lead_List, "/api/leads")
    api.add_resource(Lead_Item, "/api/leads/<string:lead_id>")
