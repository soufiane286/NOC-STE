import os

import pytest

from app import create_app
from app.cli import ensure_primary_admin, seed_reference_data
from app.extensions import db

TEST_DB = os.environ.get("TEST_DATABASE_URL", "mysql+pymysql://nocste:nocste@localhost:3306/nocste_test?charset=utf8mb4")
PW = "Passw0rd!long"


@pytest.fixture()
def app(tmp_path):
    app = create_app(SQLALCHEMY_DATABASE_URI=TEST_DB, TESTING=True, UPLOAD_DIR=str(tmp_path),
                     MIN_PASSWORD_LENGTH=10)
    with app.app_context():
        db.session.execute(db.text("DROP TABLE IF EXISTS alembic_version"))
        db.drop_all()
        db.create_all()
        seed_reference_data()
        ensure_primary_admin("admin", PW)
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


class Api:
    def __init__(self, client, token):
        self.c, self.h = client, {"Authorization": f"Bearer {token}"}

    def __getattr__(self, method):
        def call(url, json=None, **kw):
            return getattr(self.c, method)(url, json=json, headers=self.h, **kw)
        return call


def login(client, username, password=PW, change_to=None):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.get_json()
    api = Api(client, r.get_json()["token"])
    if r.get_json()["user"]["must_change_password"]:
        new = change_to or PW + "x"
        r2 = api.post("/api/auth/change-password", json={"current_password": password, "new_password": new})
        assert r2.status_code == 200, r2.get_json()
    return api


@pytest.fixture()
def admin(client):
    return login(client, "admin", PW, change_to=PW + "A")


@pytest.fixture()
def team(client, admin):
    """Create a manager and a user, return logged-in API handles."""
    for name, role in (("mgr", "MANAGER"), ("usr", "USER")):
        r = admin.post("/api/users", json={"username": name, "full_name": name.title(), "role": role, "password": PW})
        assert r.status_code == 201, r.get_json()
    return {"manager": login(client, "mgr"), "user": login(client, "usr")}


@pytest.fixture()
def site(admin):
    r = admin.post("/api/sites", json={"name": "Central", "code": "cen01", "city": "Reykjavik", "category": "CORE",
                                       "latitude": 64.1466, "longitude": -21.9426})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def type_id(admin, code):
    return next(t["id"] for t in admin.get("/api/equipment-types").get_json() if t["code"] == code)
