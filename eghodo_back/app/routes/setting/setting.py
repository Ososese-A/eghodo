from flask import current_app
from flask_restful import Resource

from app.models import user
from app.routes.common import data_response, invalid, json_body, logged_in
from app.services import ai, bachs, films
from app.utils.text_action import clean, clean_phone


def show(account):
    return {
        "email": account["email"], "company": account["company"], "phone": account["phone"], "ai": account["ai"],
        "tolerance_mm": account["tolerance_mm"], "free_scan": not account["free_scan_used"],
        "price_scan": current_app.config["PRICE_SCAN"], "price_walkthrough": current_app.config["PRICE_WALKTHROUGH"],
    }  # fmt: skip


class Settings(Resource):
    @logged_in
    def get(self, account):
        return data_response(show(account))

    @logged_in
    def patch(self, account):
        body, changes, fields = json_body(), {}, {}
        if "company" in body:
            changes["company"] = clean(body["company"], 80)
            if not changes["company"]:
                fields["company"] = "Enter the name of your company."
        if "phone" in body:
            changes["phone"] = clean_phone(body["phone"])
            if clean(body["phone"]) and not changes["phone"]:
                fields["phone"] = "Enter the number with its country code, such as +234 803 000 0000."
        if "ai" in body:
            changes["ai"] = body["ai"]
            if body["ai"] not in {"offline", "online", "off"}:
                fields["ai"] = "Choose one from the list."
        if "tolerance_mm" in body:
            changes["tolerance_mm"] = body["tolerance_mm"]
            if not isinstance(body["tolerance_mm"], int) or not 3 <= body["tolerance_mm"] <= 100:
                fields["tolerance_mm"] = "Choose between 3 and 100 mm."
        if fields:
            return invalid(**fields)
        return data_response(show(user.change(account["_id"], **changes) if changes else account))


class Setup_State(Resource):
    @logged_in
    def get(self, account):
        """What works on this computer, for the Settings screen. Keys themselves are never shown."""
        return data_response({
            "ai": ai.describe(), "films": films.describe(), "mail": current_app.config["MAIL_READY"],
            "payments": "off" if not bachs.ready() else "test" if bachs.testing() else "live",
        })  # fmt: skip


def register_routes(api):
    api.add_resource(Settings, "/api/settings")
    api.add_resource(Setup_State, "/api/settings/setup")
