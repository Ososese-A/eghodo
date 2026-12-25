from flask_restful import Resource

from app.extensions import mongo
from app.models.house import houses
from app.models.project import projects
from app.routes.common import as_text, data_response, invalid, json_body, logged_in, not_found
from app.utils.text_action import clean


def show(project, houses_in=None):
    shown = {
        "id": project["_id"],
        "name": project["name"],
        "place": project["place"],
        "created_at": as_text(project["created_at"]),
    }
    if houses_in is not None:
        shown["houses"] = [
            {"id": house["_id"], "name": house["name"], "status": house["status"], "public": house["public"]}
            for house in houses_in
        ]
    return shown


class Project_List(Resource):
    @logged_in
    def get(self, account):
        found = {}
        for house in houses.list(account["_id"], sort=(("created_at", 1),)):
            found.setdefault(house["project"], []).append(house)
        return data_response([show(item, found.get(item["_id"], [])) for item in projects.list(account["_id"])])

    @logged_in
    def post(self, account):
        body = json_body()
        name = clean(body.get("name"), 80)
        if not name:
            return invalid(name="Enter the name of the estate.")
        project = projects.add(account["_id"], name=name, place=clean(body.get("place"), 80))
        return data_response(show(project, []), 201)


class Project_Item(Resource):
    @logged_in
    def patch(self, account, project_id):
        body = json_body()
        name = clean(body.get("name"), 80)
        if not name:
            return invalid(name="Enter the name of the estate.")
        project = projects.change(account["_id"], project_id, name=name, place=clean(body.get("place"), 80))
        return data_response(show(project)) if project else not_found("estate")

    @logged_in
    def delete(self, account, project_id):
        """Only an empty estate can go, so nobody deletes a whole estate with one click."""
        if mongo.db.houses.find_one({"owner": account["_id"], "project": project_id}):
            return invalid(name="Delete the houses in this estate first.")
        mongo.db.projects.delete_one({"_id": project_id, "owner": account["_id"]})
        return data_response({"deleted": True})


def register_routes(api):
    api.add_resource(Project_List, "/api/projects")
    api.add_resource(Project_Item, "/api/projects/<string:project_id>")
