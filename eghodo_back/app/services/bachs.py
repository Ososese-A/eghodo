"""
Payments through Bachs. The buyer pays on a page of Bachs, so card numbers never come here.

An order counts as paid only after asking Bachs. The message that Bachs sends when someone pays is
just a reason to ask at once, and without it, as on a computer at home, the worker asks each minute.
"""

import hashlib
import hmac
import logging
import time
from decimal import Decimal, InvalidOperation

import requests
from flask import current_app

from app.extensions import mongo
from app.models import order

LINK_MINUTES = 1440
CLOCK_SECONDS = 300

logger = logging.getLogger(__name__)


class Payment_Error(Exception):
    pass


def ready():
    return bool(current_app.config["BACHS_SECRET_KEY"])


def testing():
    return current_app.config["BACHS_SECRET_KEY"].startswith("sk_sandbox_")


def call(method, path, **options):
    key = current_app.config["BACHS_SECRET_KEY"]
    if not key:
        raise Payment_Error("Payments are not set up yet. Put the Bachs key in the .env file.")
    host = "https://sandbox-api.bachs.io" if testing() else "https://api.bachs.io"
    headers = {"Authorization": f"Bearer {key}", **options.pop("headers", {})}
    try:
        answer = requests.request(method, f"{host}{path}", headers=headers, timeout=20, **options)
        body = answer.json()
    except (requests.RequestException, ValueError) as error:
        raise Payment_Error("Bachs is not answering. Try again in a few minutes.") from error
    if not answer.ok:
        logger.warning("bachs_refused status=%s code=%s", answer.status_code, body.get("error_code"))
        raise Payment_Error("Bachs did not accept this payment. Check the Bachs key and settings.")
    return body


def start(account, kind, target, title, amount):
    """An open order for the same thing is used again, so one house is never paid for twice."""
    for old in order.orders.list(account["_id"], target=target, status="open"):
        if refresh(old)["status"] in {"open", "paid"}:
            return order.orders.find(account["_id"], old["_id"])
    new = order.orders.add(account["_id"], kind=kind, target=target, title=title, amount=amount, status="new")
    details = {
        "pricing": {"currency": "NGN", "amount": f"{amount:.2f}"},
        "customer": {"email": account["email"], "name": account["company"]},
        "reference": new["_id"],
        "metadata": {"order": new["_id"], "kind": kind},
        "expires_in_minutes": LINK_MINUTES,
    }
    home = current_app.config["PUBLIC_URL"]
    if home.startswith("https://"):
        details |= {"success_url": f"{home}/payments", "cancel_url": f"{home}/payments"}
    try:
        checkout = call("POST", "/v1/checkout-sessions", json=details, headers={"Idempotency-Key": new["_id"]})
    except Payment_Error:
        order.mark(new["_id"], "failed")
        raise
    return order.orders.change(
        account["_id"], new["_id"], status="open", checkout_id=checkout["checkout_id"], url=checkout["checkout_url"]
    )


def refresh(item):
    """Ask Bachs how an order stands. The amount and the currency must be the ones we asked for."""
    if item["status"] != "open":
        return item
    checkout = call("GET", f"/v1/checkout-sessions/{item['checkout_id']}")
    if checkout.get("payment_status") == "succeeded" and matches(checkout, item):
        paid(item)
    elif checkout.get("status") in {"expired", "cancelled"}:
        order.mark(item["_id"], checkout["status"])
    return mongo.db.orders.find_one({"_id": item["_id"]})


def matches(checkout, item):
    try:
        enough = Decimal(str(checkout.get("amount"))) >= item["amount"]
    except InvalidOperation:
        enough = False
    good = enough and checkout.get("currency") == "NGN" and checkout.get("reference") == item["_id"]
    if not good:
        logger.error("payment_does_not_match order=%s", item["_id"])
    return good


def paid(item):
    from app.services import scans

    if order.mark(item["_id"], "paid") and item["kind"] == "scan":
        scans.start_paid(item["owner"], item["target"])


def signature_is_good(raw, header):
    """The header holds the time and one or more signatures, because Bachs may be changing its key."""
    secret = current_app.config["BACHS_WEBHOOK_SECRET"]
    parts = [part.strip().split("=", 1) for part in (header or "").split(",") if "=" in part]
    sent_at = next((value for name, value in parts if name == "t"), "")
    if not secret or not sent_at.isdigit() or abs(time.time() - int(sent_at)) > CLOCK_SECONDS:
        return False
    right = hmac.new(secret.encode(), f"{sent_at}.".encode() + raw, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(right, value) for name, value in parts if name == "v1" and value.isascii())


def order_in_message(message):
    data = message.get("data")
    checkout_id = data.get("checkout_id") if isinstance(data, dict) else None
    return mongo.db.orders.find_one({"checkout_id": checkout_id}) if isinstance(checkout_id, str) else None
