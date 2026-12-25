"""The whole way of a house through the app, with the real worker and a stand-in for Bachs."""

import hashlib
import hmac
import io
import json
import time

import pytest
from PIL import Image

from app.models import job
from app.services import bachs, emails, files, jobs
from tests.conftest import sign_up


class Fake_Bachs:
    """Answers like Bachs does, as its documentation describes."""

    def __init__(self):
        self.checkouts = {}
        self.extra = {}

    def __call__(self, method, path, **options):
        if method == "POST":
            sent = options["json"]
            number = f"chk_{len(self.checkouts)}"
            self.checkouts[number] = {
                "checkout_id": number, "checkout_url": f"https://pay.example/{number}", "status": "open",
                "payment_status": None, "amount": sent["pricing"]["amount"], "currency": sent["pricing"]["currency"],
                "reference": sent["reference"],
            }  # fmt: skip
            self.sent = sent
            return self.checkouts[number]
        return {**self.checkouts[path.rsplit("/", 1)[1]], **self.extra}

    def pay(self, number="chk_0"):
        self.checkouts[number].update(status="completed", payment_status="succeeded")


@pytest.fixture
def shop(monkeypatch):
    shop = Fake_Bachs()
    monkeypatch.setattr(bachs, "call", shop)
    return shop


def work():
    while jobs.work_once():
        pass


def make_house(http, headers, samples, names=("1_ground_floor.dxf", "2_first_floor.dxf")):
    project = http.post("/api/projects", json={"name": "Lekki Gardens", "place": "Lekki"}, headers=headers).json["data"]
    house = http.post("/api/houses", json={"name": "Terrace", "project": project["id"]}, headers=headers).json["data"]
    sent = {"files": [((samples / name).open("rb"), name) for name in names]}
    answer = http.post(f"/api/houses/{house['id']}/drawings", data=sent, headers=headers)
    assert answer.status_code == 202, answer.json
    return house["id"]


def test_from_drawing_to_a_buyer(http, headers, samples, shop, db, app, monkeypatch):
    house = make_house(http, headers, samples)
    path = f"/api/houses/{house}"
    work()
    seen = http.get(path, headers=headers).json["data"]
    assert seen["status"] == "check" and len(seen["plan"]["storeys"]) == 2

    # The developer checks the plan and approves it.
    assert (
        http.put(
            f"{path}/plan", json={"storeys": seen["plan"]["storeys"], "furnished": False}, headers=headers
        ).status_code
        == 202
    )
    assert http.post(f"{path}/publish", headers=headers).status_code == 409
    work()
    seen = http.get(path, headers=headers).json["data"]
    assert seen["status"] == "ready"
    model = http.get(seen["walkthrough"]["model"])
    assert model.status_code == 200 and model.data[:4] == b"glTF"

    # It can be seen at home, but shared only after paying.
    assert http.post(f"{path}/publish", headers=headers).status_code == 402
    order = http.post("/api/orders", json={"kind": "walkthrough", "target": house, "amount": 1}, headers=headers).json[
        "data"
    ]
    assert shop.sent["pricing"] == {"currency": "NGN", "amount": "750000.00"} and "success_url" not in shop.sent
    again = http.post("/api/orders", json={"kind": "walkthrough", "target": house}, headers=headers).json["data"]
    assert again["id"] == order["id"]
    shop.pay()
    assert http.get(f"/api/orders/{order['id']}", headers=headers).json["data"]["status"] == "paid"
    token = http.post(f"{path}/publish", headers=headers).json["data"]["token"]

    # A buyer opens it without a login and leaves a phone number.
    public = http.get(f"/api/public/houses/{token}").json["data"]
    assert public["company"] == "Adùnní Homes" and http.get(public["walkthrough"]["scene"]).status_code == 200
    lead = {"name": "Tunde", "phone": "+44 7700 900123", "agreed": False}
    assert "agreed" in http.post(f"/api/public/houses/{token}/leads", json=lead).json["error"]["fields"]
    assert http.post(f"/api/public/houses/{token}/leads", json={**lead, "agreed": True}).status_code == 201

    # The first try to send the email fails, and the second one works.
    outbox = []

    def broken(message):
        raise OSError

    monkeypatch.setattr(emails.mail, "send", broken)
    emails.send_waiting()
    waiting = db.emails.find_one({"status": "waiting"})
    assert waiting["tries"] == 1
    db.emails.update_one({"_id": waiting["_id"]}, {"$set": {"next_at": waiting["created_at"]}})
    monkeypatch.setattr(emails.mail, "send", outbox.append)
    emails.send_waiting()
    assert len(outbox) == 1 and "+447700900123" in outbox[0].body

    # The buyer asks to be forgotten.
    person = http.get("/api/leads", headers=headers).json["data"][0]
    http.delete(f"/api/leads/{person['id']}", headers=headers)
    assert not db.leads.count_documents({}) and not db.emails.count_documents({"lead": person["id"]})

    http.patch(path, json={"public": False}, headers=headers)
    assert http.get(f"/api/public/houses/{token}").status_code == 404


def test_from_scan_to_a_fixed_snag(http, headers, samples, shop, db):
    house = make_house(http, headers, samples, ("house.ifc",))
    work()
    scan_file = lambda: {"scan": ((samples / "site_scan.laz").open("rb"), "plot 4.laz"), "plot": "Plot 4"}  # noqa: E731
    scan = http.post(f"/api/houses/{house}/scans", data=scan_file(), headers=headers).json["data"]
    assert scan["free"] and scan["status"] == "waiting"
    # Only the first one is free.
    second = http.post(f"/api/houses/{house}/scans", data=scan_file(), headers=headers).json["data"]
    assert second["status"] == "needs_payment"

    work()
    seen = http.get(f"/api/scans/{scan['id']}", headers=headers).json["data"]
    assert seen["status"] == "done", seen["error"]
    about = json.loads(http.get(seen["heat_about"]).data)
    assert len(http.get(seen["heat"]).data) == about["count"] * 8
    snags = http.get(f"/api/houses/{house}/snags?scan={scan['id']}", headers=headers).json["data"]
    assert len(snags) == 7 and all(snag["steps"] and snag["room_name"] for snag in snags)

    # A contractor gets a link that shows only their own work.
    wall = next(snag for snag in snags if "35 mm" in snag["text"])
    http.patch(f"/api/snags/{wall['id']}", json={"assignee": "Musa", "due": "2027-01-15"}, headers=headers)
    url = http.post(f"/api/houses/{house}/links", json={"assignee": "Musa"}, headers=headers).json["data"]["url"]
    token = url.rsplit("/", 1)[1]
    listed = http.get(f"/api/public/fixes/{token}").json["data"]
    assert [snag["id"] for snag in listed["snags"]] == [wall["id"]]
    assert http.post(f"/api/public/fixes/{token}/{snags[0]['id']}", json={"fixed": True}).status_code == 404
    photo = io.BytesIO()
    Image.new("RGB", (3000, 2000), "red").save(photo, "JPEG")
    photo.seek(0)
    sent = http.post(f"/api/public/fixes/{token}/{wall['id']}/photos", data={"photo": (photo, "wall.jpg")})
    assert (
        sent.status_code == 201 and Image.open(io.BytesIO(http.get(sent.json["data"]["photos"][0]).data)).width == 1600
    )
    http.post(f"/api/public/fixes/{token}/{wall['id']}", json={"fixed": True, "comment": "Wall rebuilt"})
    done = next(
        s for s in http.get(f"/api/houses/{house}/snags", headers=headers).json["data"] if s["id"] == wall["id"]
    )
    assert done["status"] == "fixed" and [line["who"] for line in done["history"]] == [
        "Eghodo",
        "Adùnní Homes",
        "Musa",
        "Musa",
    ]

    # Checking the scan again keeps what people worked on and adds nothing twice.
    assert http.post(f"/api/scans/{scan['id']}/again", json={}, headers=headers).status_code == 202
    work()
    snags = http.get(f"/api/houses/{house}/snags?scan={scan['id']}", headers=headers).json["data"]
    assert len(snags) == 7 and next(s for s in snags if s["id"] == wall["id"])["status"] == "fixed"

    report = http.get(f"/api/houses/{house}/report.pdf?scan={scan['id']}", headers=headers)
    assert report.data[:5] == b"%PDF-" and len(report.data) > 20_000
    table = http.get(f"/api/houses/{house}/report.csv", headers=headers).get_data(as_text=True)
    assert table.count("\r\n") == 8 and "Musa" in table

    # A payment starts the second scan.
    order = http.post("/api/orders", json={"kind": "scan", "target": second["id"]}, headers=headers).json["data"]
    shop.pay()
    http.get(f"/api/orders/{order['id']}", headers=headers)
    assert db.scans.find_one({"_id": second["id"]})["status"] == "waiting"


def test_a_broken_scan_gives_the_free_one_back(http, headers, samples, db):
    house = make_house(http, headers, samples)
    work()
    http.post(f"/api/houses/{house}/scans", data={"scan": (io.BytesIO(b"no scan"), "a.laz")}, headers=headers)
    work()
    scan = http.get(f"/api/houses/{house}/scans", headers=headers).json["data"][0]
    assert scan["status"] == "failed" and "not a scan" in scan["error"]
    assert http.get("/api/settings", headers=headers).json["data"]["free_scan"]


def test_companies_never_see_each_other(http, headers, samples, db):
    house = make_house(http, headers, samples)
    work()
    snag = http.post(f"/api/houses/{house}/snags", json={"note": "Paint is peeling"}, headers=headers).json["data"]
    other = sign_up(http, "other@example.com", "Other Homes")
    project = db.projects.find_one({})["_id"]
    tries = [
        ("get", f"/api/houses/{house}", None), ("patch", f"/api/houses/{house}", {"name": "x"}),
        ("delete", f"/api/houses/{house}", None), ("post", f"/api/houses/{house}/publish", {}),
        ("put", f"/api/houses/{house}/plan", {}), ("post", f"/api/houses/{house}/text", {}),
        ("get", f"/api/houses/{house}/report.pdf", None), ("post", f"/api/houses/{house}/links", {"assignee": "x"}),
        ("patch", f"/api/snags/{snag['id']}", {"status": "accepted"}), ("delete", f"/api/snags/{snag['id']}", None),
        ("post", "/api/orders", {"kind": "walkthrough", "target": house}), ("post", "/api/houses", {"name": "x", "project": project}),
        ("patch", f"/api/projects/{project}", {"name": "x"}),
    ]  # fmt: skip
    for method, path, body in tries:
        answer = getattr(http, method)(path, json=body, headers=other)
        assert answer.status_code == 404, (method, path, answer.json)
        assert getattr(http, method)(path, json=body).status_code == 401
    assert http.get("/api/projects", headers=other).json["data"] == []
    assert http.get(f"/api/houses/{house}/snags", headers=other).json["data"] == []
    assert db.houses.find_one({"_id": house})["name"] == "Terrace"


def test_files_only_open_with_a_signed_address(app, http):
    place = files.folder("houses", "a")
    (place / "scene.json").write_text("{}")
    good = files.address(place / "scene.json")
    assert http.get(good).status_code == 200
    assert http.get(good.replace("/api/files/", "/api/files/x")).status_code == 404
    from itsdangerous import URLSafeTimedSerializer

    forged = URLSafeTimedSerializer("some-other-secret", salt="file").dumps("../../.env")
    assert http.get(f"/api/files/{forged}/x").status_code == 404


def test_logins(http, headers, db):
    login = {"email": "dev@example.com", "password": "long password 1"}
    assert http.post("/api/auth/log-in", json=login).status_code == 200
    assert "email" in http.post("/api/auth/sign-up", json={**login, "company": "x"}).json["error"]["fields"]
    http.post("/api/auth/forgot-password", json={"email": login["email"]})
    token = db.emails.find_one({})["text"].split("#")[1].split()[0]
    assert http.post("/api/auth/new-password", json={"token": token, "password": "another password"}).status_code == 200
    # The link works once, and the old login has ended.
    assert http.post("/api/auth/new-password", json={"token": token, "password": "another password"}).status_code == 410
    assert http.get("/api/projects", headers=headers).status_code == 401
    for _ in range(8):
        answer = http.post("/api/auth/log-in", json=login)
    assert answer.status_code == 401
    assert http.post("/api/auth/log-in", json={**login, "password": "another password"}).status_code == 429


def test_messages_from_bachs(http, headers, db, shop):
    owner = db.users.find_one({})
    house = db.houses.insert_one({"_id": "h1", "owner": owner["_id"], "name": "Terrace"}).inserted_id
    order = http.post("/api/orders", json={"kind": "walkthrough", "target": house}, headers=headers).json["data"]
    raw = json.dumps({"type": "collection.succeeded", "data": {"checkout_id": "chk_0"}}).encode()

    def send(secret=b"whsec_test", at=None):
        at = str(int(at or time.time()))
        right = hmac.new(secret, at.encode() + b"." + raw, hashlib.sha256).hexdigest()
        return http.post("/api/bachs/messages", data=raw, headers={"X-Bachs-Signature-V2": f"t={at},v1=00,v1={right}"})

    status = lambda: db.orders.find_one({"_id": order["id"]})["status"]  # noqa: E731
    assert send(b"wrong").status_code == 400
    assert send(at=time.time() - 900).status_code == 400
    # A signed message alone is not enough: Bachs itself must say that the full amount came in.
    assert send().status_code == 200 and status() == "open"
    shop.pay()
    shop.extra = {"amount": "100.00"}
    assert send().status_code == 200 and status() == "open"
    shop.extra = {}
    assert send().status_code == 200 and status() == "paid"
    shop.checkouts["chk_0"]["status"] = "expired"
    assert send().status_code == 200 and status() == "paid"


def test_the_same_work_is_not_queued_twice_and_lost_work_starts_again(app, db):
    first, second = job.add("a", "read_drawings", "h"), job.add("a", "read_drawings", "h")
    assert first["_id"] == second["_id"]
    for _ in range(job.MOST_TRIES):
        assert job.take()["_id"] == first["_id"]
        assert job.take() is None
        old = db.jobs.find_one({})["alive_at"] - 2 * job.STALE
        db.jobs.update_one({}, {"$set": {"alive_at": old}})
    assert job.take() is None and job.lost()["_id"] == first["_id"]


def test_backup_comes_back(app, http, headers, db):
    from app.services import backup

    path = backup.create()
    db.users.delete_many({})
    assert backup.restore(path)["users"] == 1
    assert http.get("/api/settings", headers=headers).json["data"]["company"] == "Adùnní Homes"
