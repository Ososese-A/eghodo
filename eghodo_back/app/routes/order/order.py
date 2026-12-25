import json

from flask import current_app, request
from flask_restful import Resource

from app.models.house import houses
from app.models.order import is_paid, orders
from app.models.scan import scans
from app.routes.common import as_text, data_response, error_response, json_body, logged_in, not_found
from app.services import bachs


def show(order):
    return {
        "id": order["_id"], "kind": order["kind"], "target": order["target"], "title": order["title"],
        "amount": order["amount"], "status": order["status"], "created_at": as_text(order["created_at"]),
        "url": order.get("url") if order["status"] == "open" else None,
    }  # fmt: skip


class Order_List(Resource):
    @logged_in
    def get(self, account):
        return data_response([show(order) for order in orders.list(account["_id"]) if order["status"] != "failed"])

    @logged_in
    def post(self, account):
        """Open a payment page for one walkthrough or one scan. The price is always set here."""
        body = json_body()
        kind, target = body.get("kind"), body.get("target")
        table = {"walkthrough": houses, "scan": scans}.get(kind)
        thing = table.find(account["_id"], target) if table is not None and isinstance(target, str) else None
        if not thing:
            return not_found("item")
        if is_paid(account["_id"], target):
            return error_response("PAID", "This is already paid.", 409)
        if kind == "scan" and thing["status"] != "needs_payment":
            return error_response("NOT_NEEDED", "This scan does not need a payment.", 409)
        name = thing["name"] if kind == "walkthrough" else thing["plot"] or thing["name"]
        title = f"Walkthrough: {name}" if kind == "walkthrough" else f"Scan report: {name}"
        price = current_app.config["PRICE_WALKTHROUGH" if kind == "walkthrough" else "PRICE_SCAN"]
        try:
            return data_response(show(bachs.start(account, kind, target, title, price)), 201)
        except bachs.Payment_Error as error:
            return error_response("PAYMENT_FAILED", str(error), 502)


class Order_Item(Resource):
    @logged_in
    def get(self, account, order_id):
        """Asks Bachs again, so the page knows it soon after someone paid."""
        order = orders.find(account["_id"], order_id)
        if not order:
            return not_found("payment")
        try:
            return data_response(show(bachs.refresh(order)))
        except bachs.Payment_Error as error:
            return error_response("PAYMENT_FAILED", str(error), 502)


class Bachs_Message(Resource):
    def post(self):
        raw = request.get_data()
        if not bachs.signature_is_good(raw, request.headers.get("X-Bachs-Signature-V2")):
            return error_response("BAD_SIGNATURE", "The signature is wrong.", 400)
        try:
            message = json.loads(raw)
        except ValueError:
            message = {}
        order = bachs.order_in_message(message) if isinstance(message, dict) else None
        if order:
            try:
                bachs.refresh(order)
            except bachs.Payment_Error:
                # Bachs sends the message again later when it does not get a good answer.
                return error_response("TRY_AGAIN", "Try again later.", 503)
        return data_response({"received": True})


def register_routes(api):
    api.add_resource(Order_List, "/api/orders")
    api.add_resource(Order_Item, "/api/orders/<string:order_id>")
    api.add_resource(Bachs_Message, "/api/bachs/messages")
