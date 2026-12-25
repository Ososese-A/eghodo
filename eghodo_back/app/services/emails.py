"""Emails wait in the database until they are sent, so a broken connection never loses a lead."""

import logging
from datetime import timedelta

from flask import current_app
from flask_mail import Message

from app.extensions import mail, mongo
from app.models.table import Table
from app.utils.time_action import utcnow

WAITS = (1, 5, 30, 120, 600)
emails = Table("emails")
logger = logging.getLogger(__name__)


def queue(owner, to, subject, text, **about):
    emails.add(owner, to=to, subject=subject, text=text, status="waiting", tries=0, next_at=utcnow(), **about)


def send_waiting():
    """Send what is due. Each failed try waits longer than the one before."""
    if not current_app.config["MAIL_READY"]:
        return
    for item in list(mongo.db.emails.find({"status": "waiting", "next_at": {"$lte": utcnow()}}).limit(20)):
        try:
            mail.send(Message(item["subject"], recipients=[item["to"]], body=item["text"]))
            change = {"status": "sent", "sent_at": utcnow()}
        except Exception as error:  # Mail servers fail in many ways, and none may stop the worker.
            logger.warning("email_failed kind=%s try=%s", type(error).__name__, item["tries"] + 1)
            tries = item["tries"] + 1
            if tries > len(WAITS):
                change = {"status": "failed", "tries": tries}
            else:
                change = {"tries": tries, "next_at": utcnow() + timedelta(minutes=WAITS[tries - 1])}
        mongo.db.emails.update_one({"_id": item["_id"]}, {"$set": change})
