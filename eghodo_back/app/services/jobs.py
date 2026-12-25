"""The worker. It does the slow work one after another, sends emails and asks about open payments."""

import logging
import threading
import time

from flask import current_app

from app.extensions import mongo
from app.models import job
from app.models.film import films as film_table
from app.models.house import houses
from app.models.order import waiting
from app.models.scan import scans as scan_table
from app.models.snag import snags
from app.models.user import find as find_user
from app.readers.Reader_base import Reader_Error
from app.services import ai, bachs, emails, files, films, plans, scan_fit, scans, scene_file, words

PLAIN_ERRORS = (Reader_Error, scan_fit.Fit_Error, films.Film_Error, ai.AI_Error)
BROKEN = "Something went wrong on our side. Try again, and tell us if it happens twice."

logger = logging.getLogger(__name__)


def work_forever(wanted=lambda: True):
    """Work until `wanted` says no. The piece of work at hand is always finished first."""
    asked_at = 0.0
    while wanted():
        try:
            busy = work_once()
            emails.send_waiting()
            if time.monotonic() - asked_at > 60:
                asked_at = time.monotonic()
                ask_about_payments()
        except Exception:
            # For example when MongoDB is away for a moment. The next round tries again.
            logger.exception("worker_round_failed")
            busy = False
            time.sleep(5)
        if not busy:
            time.sleep(1)


def work_once():
    """Do one piece of work. False when there was none."""
    lost = job.lost()
    if lost:
        fail(lost, "This stopped twice. The file may be too large for the memory of this computer.")
    item = job.take()
    if not item:
        return False
    done = threading.Event()
    app = current_app._get_current_object()

    def say_alive():
        while not done.wait(10):
            with app.app_context():
                try:
                    job.alive(item["_id"])
                except Exception:
                    logger.warning("heartbeat_failed")

    threading.Thread(target=say_alive, daemon=True).start()
    try:
        WORK[item["kind"]](item, lambda text: job.step(item["_id"], text))
        job.finish(item["_id"], "done")
    except PLAIN_ERRORS as error:
        fail(item, str(error))
    except Exception:
        logger.exception("job_failed kind=%s", item["kind"])
        fail(item, BROKEN)
    finally:
        done.set()
    return True


def fail(item, error):
    job.finish(item["_id"], "failed", error)
    owner, target, kind = item["owner"], item["target"], item["kind"]
    if kind in {"read_drawings", "build_house"}:
        houses.change(owner, target, status="failed", error=error)
    elif kind == "check_scan":
        scans.failed(owner, target, error)
    elif kind == "make_film":
        film_table.change(owner, target, status="failed", error=error)
    elif kind == "sort_note":
        snags.change(owner, target, sorting=False)
    elif kind == "write_about":
        houses.change(owner, target, writing=False, writing_error=error)


def ask_about_payments():
    if not bachs.ready():
        return
    for item in waiting():
        try:
            bachs.refresh(item)
        except bachs.Payment_Error:
            return


# The kinds of work


def read_drawings(item, say):
    house = houses.find(item["owner"], item["target"])
    if not house:
        return
    say("Reading the drawings")
    plan = plans.read(house)
    houses.change(
        item["owner"],
        house["_id"],
        status="check",
        plan=plans.without_faces(plan),
        read_plan=plans.without_faces(plan),
        error="",
    )


def build_house(item, say):
    owner, house = item["owner"], houses.find(item["owner"], item["target"])
    if not house:
        return
    say("Building the rooms and working out the daylight")
    # Each build has its own folder, so people who are looking at the old one are not disturbed.
    version = item["_id"]
    scene_file.make(plans.ready_to_build(house), files.folder("houses", house["_id"], version), house["furnished"])
    old = house.get("version")
    houses.change(owner, house["_id"], status="ready", version=version, error="", video=None)
    if old and old != version:
        files.remove("houses", house["_id"], old)
    if not house.get("about"):
        write_about(item, say, quiet=True)


def write_about(item, say, quiet=False):
    """Write the text for the public page. After a build this is an extra, so a missing AI is no problem."""
    owner, house = item["owner"], houses.find(item["owner"], item["target"])
    mode = find_user(owner)["ai"]
    try:
        if mode == "off":
            raise ai.AI_Error("The AI is switched off in Settings.")
        say("The AI is writing about the house")
        with ai.open_ai(mode) as ask:
            about = words.about_house(ask, house)
        if not about:
            raise ai.AI_Error("The AI gave no usable text. Try again, or write your own.")
        houses.change(owner, house["_id"], about=about, writing=False, writing_error="")
    except ai.AI_Error:
        if not quiet:
            raise


def check_scan(item, say):
    owner, scan = item["owner"], scan_table.find(item["owner"], item["target"])
    if not scan:
        return
    scan_table.change(owner, scan["_id"], status="working")
    scans.check(scan, say)
    found = snags.list(owner, scan=scan["_id"], touched=False)
    mode = find_user(owner)["ai"]
    if not found or mode == "off":
        return
    say("The AI is writing how to fix each problem")
    try:
        with ai.open_ai(mode) as ask:
            for snag_id, fix in words.fixes(ask, found).items():
                snags.change(owner, snag_id, **fix)
    except ai.AI_Error as error:
        # The report is complete without it, because every snag already has plain steps.
        logger.warning("fixes_without_ai reason=%s", error)


def sort_note(item, say):
    owner, snag = item["owner"], snags.find(item["owner"], item["target"])
    if not snag:
        return
    house = houses.find(owner, snag["house"])
    rooms = [{**room, "storey": number} for number, storey in enumerate((house.get("plan") or {}).get("storeys", []))
             for room in storey["rooms"]]  # fmt: skip
    say("The AI is sorting your note")
    with ai.open_ai(find_user(owner)["ai"]) as ask:
        found = words.sort_note(ask, snag["note"], rooms) or {}
    # What a person already filled in stays.
    chosen = set(snag.get("chosen", []))
    snags.change(owner, snag["_id"], sorting=False, **{key: value for key, value in found.items() if key not in chosen})


def make_film(item, say):
    owner, film = item["owner"], film_table.find(item["owner"], item["target"])
    if not film:
        return
    place = files.folder("films", film["_id"])
    content, ending = films.make(place / film["picture"], film["move"], say)
    (place / f"film{ending}").write_bytes(content)
    film_table.change(owner, film["_id"], status="done", file=f"film{ending}")


WORK = {
    "read_drawings": read_drawings, "build_house": build_house, "write_about": write_about,
    "check_scan": check_scan, "sort_note": sort_note, "make_film": make_film,
}  # fmt: skip


def open_work():
    return mongo.db.jobs.count_documents({"status": {"$in": ["waiting", "working"]}})
