import os
import sys
import uuid
from pathlib import Path

import pytest
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from app import create_app
from app.extensions import mongo
from app.readers.DXF_plans import DXF_plans
from app.readers.IFC_model import IFC_model

URI = os.getenv("TEST_MONGO_URI", "mongodb://127.0.0.1:27017")
BACK = Path(__file__).resolve().parents[1]
SAMPLES = BACK / "samples" / "house"


@pytest.fixture(scope="session")
def client_for_tests():
    client = MongoClient(URI, serverSelectionTimeoutMS=2000, tz_aware=True)
    try:
        client.admin.command("ping")
    except PyMongoError:
        pytest.exit("Start MongoDB before running the tests, or set TEST_MONGO_URI.", returncode=2)
    return client


@pytest.fixture(scope="session")
def samples():
    """The test house. It is made once, because its scan has millions of points."""
    sys.path.insert(0, str(BACK / "samples"))
    import make_house

    if not (SAMPLES / "site_scan.laz").exists():
        make_house.make()
    clean = SAMPLES / "clean_scan.laz"
    if not clean.exists():
        make_house.scan(clean, defects=False, seed=9)
    return SAMPLES


@pytest.fixture(scope="session")
def dxf_plan(samples):
    return DXF_plans().read([samples / "1_ground_floor.dxf", samples / "2_first_floor.dxf"])


@pytest.fixture(scope="session")
def ifc_plan(samples):
    return IFC_model().read([samples / "house.ifc"])


@pytest.fixture
def app(client_for_tests, tmp_path):
    """A real app on its own empty database, which is dropped afterwards."""
    name = f"eghodo_test_{uuid.uuid4().hex[:10]}"
    app = create_app(
        {
            "TESTING": True,
            "MONGO_CLIENT": client_for_tests,
            "MONGO_DB": name,
            "JWT_SECRET_KEY": "test-only-secret-that-is-long-enough",
            "DATA_DIR": str(tmp_path / "data"),
            "FRONT_DIST": str(tmp_path / "dist"),
            "PUBLIC_URL": "http://localhost:5070",
            "BACHS_SECRET_KEY": "sk_sandbox_test",
            "BACHS_WEBHOOK_SECRET": "whsec_test",
            "MODELS_DIR": str(tmp_path / "no-models"),
            "LLAMA_SERVER": str(tmp_path / "no-server"),
            "ANTHROPIC_API_KEY": "",
            "COMFY_WORKFLOW": "",
            "MAIL_READY": True,
            "MAIL_DEFAULT_SENDER": "hello@example.com",
        }
    )
    with app.app_context():
        yield app
    client_for_tests.drop_database(name)


@pytest.fixture
def db(app):
    return mongo.db


@pytest.fixture
def http(app):
    return app.test_client()


@pytest.fixture(autouse=True)
def fresh_limits():
    from app.services import auth

    auth._tries.clear()


def sign_up(http, email="dev@example.com", company="Adùnní Homes"):
    answer = http.post("/api/auth/sign-up", json={"email": email, "password": "long password 1", "company": company})
    return {"Authorization": f"Bearer {answer.json['data']['token']}"}


@pytest.fixture
def headers(http):
    return sign_up(http)
