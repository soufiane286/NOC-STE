from datetime import timedelta

from app.extensions import db
from app.models import UserSession, utcnow

from .conftest import PW, login, type_id


# ---------- authentication ----------

def test_login_requires_password_change_first(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": PW})
    token = r.get_json()["token"]
    blocked = client.get("/api/sites", headers={"Authorization": f"Bearer {token}"})
    assert blocked.status_code == 403
    assert blocked.get_json()["error"]["code"] == "password_change_required"


def test_bad_credentials_and_lockout(client, app):
    for _ in range(app.config["MAX_FAILED_LOGINS"]):
        assert client.post("/api/auth/login", json={"username": "admin", "password": "nope"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": PW}).status_code == 423


def test_unauthenticated_and_expired_session(client, admin):
    assert client.get("/api/sites").status_code == 401
    assert admin.get("/api/sites").status_code == 200
    for s in UserSession.query.all():
        s.expires_at = utcnow() - timedelta(minutes=1)
    db.session.commit()
    assert admin.get("/api/sites").status_code == 401


def test_logout_revokes(admin):
    assert admin.post("/api/auth/logout").status_code == 200
    assert admin.get("/api/auth/me").status_code == 401


def test_weak_password_rejected(admin):
    r = admin.post("/api/users", json={"username": "x", "full_name": "X", "role": "USER", "password": "short"})
    assert r.status_code == 422


# ---------- permissions (backend-enforced) ----------

def test_only_admin_manages_infrastructure(team, admin, site):
    tid = type_id(admin, "PE")
    for who in team.values():
        assert who.get("/api/sites").status_code == 200
        assert who.get(f"/api/sites/{site['id']}").status_code == 200
        assert who.post("/api/sites", json={"name": "S", "code": "S1", "category": "POP"}).status_code == 403
        assert who.put(f"/api/sites/{site['id']}", json={"name": "Hack", "row_version": 1}).status_code == 403
        assert who.delete(f"/api/sites/{site['id']}").status_code == 403
        assert who.patch(f"/api/sites/{site['id']}/status", json={"status": "DOWN"}).status_code == 403
        assert who.post("/api/equipment", json={"name": "E", "site_id": site["id"],
                                                 "equipment_type_id": tid}).status_code == 403
        assert who.post("/api/equipment-types", json={"code": "X", "name": "X", "domain": "IT"}).status_code == 403
        assert who.post("/api/manufacturers", json={"name": "Acme"}).status_code == 403
        assert who.post(f"/api/sites/{site['id']}/locations", json={"name": "R", "kind": "OTHER"}).status_code == 403
        assert who.get("/api/users").status_code == 403
        assert who.get("/api/activity").status_code == 403
        # entity history is readable
        assert who.get(f"/api/activity?entity_type=site&entity_id={site['id']}").status_code == 200


def test_admin_role_not_assignable_and_primary_protected(admin, team):
    r = admin.post("/api/users", json={"username": "boss", "full_name": "B", "role": "ADMIN", "password": PW})
    assert r.status_code == 422
    me = admin.get("/api/auth/me").get_json()["user"]
    assert admin.patch(f"/api/users/{me['id']}", json={"role": "USER"}).status_code == 403
    assert admin.patch(f"/api/users/{me['id']}", json={"is_active": False}).status_code in (400, 403)


def test_disable_user_revokes_sessions(admin, team):
    users = admin.get("/api/users").get_json()["items"]
    usr = next(u for u in users if u["username"] == "usr")
    assert admin.patch(f"/api/users/{usr['id']}", json={"is_active": False}).status_code == 200
    assert team["user"].get("/api/sites").status_code == 401


def test_password_reset_forces_change(client, admin, team):
    usr = next(u for u in admin.get("/api/users").get_json()["items"] if u["username"] == "usr")
    temp = admin.post(f"/api/users/{usr['id']}/reset-password").get_json()["temporary_password"]
    assert team["user"].get("/api/sites").status_code == 401  # old session revoked
    login(client, "usr", temp)


# ---------- sites ----------

def test_site_crud_and_validation(admin, site):
    assert site["code"] == "CEN01" and site["status"] == "UNKNOWN" and site["status_source"] == "MANUAL"
    assert admin.post("/api/sites", json={"name": "Dup", "code": "CEN01", "category": "POP"}).status_code == 409
    bad = admin.post("/api/sites", json={"name": "B", "code": "B", "category": "POP", "latitude": 95})
    assert bad.status_code == 422 and "latitude" in bad.get_json()["error"]["fields"]
    half = admin.post("/api/sites", json={"name": "B", "code": "B", "category": "POP", "latitude": 10})
    assert half.status_code == 422

    r = admin.put(f"/api/sites/{site['id']}", json={"city": "Akureyri", "row_version": site["row_version"]})
    assert r.status_code == 200 and r.get_json()["row_version"] == site["row_version"] + 1
    stale = admin.put(f"/api/sites/{site['id']}", json={"city": "X", "row_version": site["row_version"]})
    assert stale.status_code == 409

    st = admin.patch(f"/api/sites/{site['id']}/status", json={"status": "DEGRADED", "status_note": "power"})
    assert st.get_json()["status"] == "DEGRADED" and st.get_json()["status_updated_at"]

    hist = admin.get(f"/api/activity?entity_type=site&entity_id={site['id']}").get_json()["items"]
    assert [h["action"] for h in hist] == ["STATUS_CHANGE", "UPDATE", "CREATE"]


def test_site_delete_blocked_by_equipment(admin, site):
    e = admin.post("/api/equipment", json={"name": "PE1", "site_id": site["id"],
                                            "equipment_type_id": type_id(admin, "PE")})
    assert e.status_code == 201
    r = admin.delete(f"/api/sites/{site['id']}")
    assert r.status_code == 409 and "equipment" in r.get_json()["error"]["message"]
    assert admin.delete(f"/api/equipment/{e.get_json()['id']}").status_code == 204
    assert admin.delete(f"/api/sites/{site['id']}").status_code == 204


def test_site_links(admin, site):
    other = admin.post("/api/sites", json={"name": "North", "code": "N1", "category": "POP"}).get_json()
    r = admin.post(f"/api/sites/{site['id']}/links", json={"other_site_id": other["id"], "link_type": "FIBER"})
    assert r.status_code == 201
    dup = admin.post(f"/api/sites/{other['id']}/links", json={"other_site_id": site["id"], "link_type": "FIBER"})
    assert dup.status_code == 409
    detail = admin.get(f"/api/sites/{other['id']}").get_json()
    assert detail["links"][0]["other_site"]["code"] == "CEN01"


# ---------- equipment ----------

def _rack(admin, site, height=10):
    loc = admin.post(f"/api/sites/{site['id']}/locations", json={"name": "Room A", "kind": "EQUIPMENT_ROOM"})
    rack = admin.post(f"/api/locations/{loc.get_json()['id']}/racks", json={"name": "R01", "height_u": height})
    return loc.get_json(), rack.get_json()


def test_equipment_validation_uniqueness(admin, site):
    tid = type_id(admin, "AGG")
    base = {"site_id": site["id"], "equipment_type_id": tid}
    r = admin.post("/api/equipment", json=base | {"name": "AGG1", "hostname": "agg1", "management_ip": "10.0.0.1",
                                                   "mac_address": "001a.2b3c.4d5e"})
    assert r.status_code == 201
    assert r.get_json()["mac_address"] == "00:1A:2B:3C:4D:5E"
    dup = admin.post("/api/equipment", json=base | {"name": "AGG2", "hostname": "agg1", "management_ip": "10.0.0.1"})
    errs = dup.get_json()["error"]["fields"]
    assert dup.status_code == 422 and "hostname" in errs and "management_ip" in errs
    bad = admin.post("/api/equipment", json=base | {"name": "X", "management_ip": "10.0.0.300", "mac_address": "zz"})
    assert set(bad.get_json()["error"]["fields"]) >= {"management_ip", "mac_address"}
    assert admin.post("/api/equipment", json=base | {"name": "X", "site_id": 9999}).status_code == 422


def test_rack_overlap_prevented(admin, site):
    _, rack = _rack(admin, site, height=10)
    tid = type_id(admin, "SWITCH")
    mk = lambda name, pos, units=1: admin.post("/api/equipment", json={  # noqa: E731
        "name": name, "site_id": site["id"], "equipment_type_id": tid, "rack_id": rack["id"],
        "rack_position": pos, "rack_units": units})
    a = mk("SW1", 1, 2)
    assert a.status_code == 201 and a.get_json()["location"]["name"] == "Room A"
    assert mk("SW2", 2).status_code == 422          # overlaps U1-U2
    assert mk("SW3", 10, 2).status_code == 422      # exceeds rack height
    assert mk("SW4", 3).status_code == 201
    info = admin.get(f"/api/racks/{rack['id']}").get_json()
    assert info["used_u"] == 3 and info["free_u"] == 7
    shrink = admin.put(f"/api/racks/{rack['id']}", json={"height_u": 2})
    assert shrink.status_code == 409


def test_rack_must_belong_to_site(admin, site):
    other = admin.post("/api/sites", json={"name": "Other", "code": "O1", "category": "POP"}).get_json()
    _, rack = _rack(admin, other)
    r = admin.post("/api/equipment", json={"name": "X", "site_id": site["id"], "rack_id": rack["id"],
                                           "equipment_type_id": type_id(admin, "SERVER")})
    assert r.status_code == 422 and "rack_id" in r.get_json()["error"]["fields"]


def test_documents(admin, team, site):
    import io

    e = admin.post("/api/equipment", json={"name": "SRV", "site_id": site["id"],
                                            "equipment_type_id": type_id(admin, "SERVER")}).get_json()
    up = admin.c.post(f"/api/equipment/{e['id']}/documents", headers=admin.h, content_type="multipart/form-data",
                      data={"file": (io.BytesIO(b"hello"), "notes.txt")})
    assert up.status_code == 201
    doc = up.get_json()
    bad = admin.c.post(f"/api/equipment/{e['id']}/documents", headers=admin.h, content_type="multipart/form-data",
                       data={"file": (io.BytesIO(b"x"), "evil.exe")})
    assert bad.status_code == 422
    dl = team["user"].get(f"/api/equipment/{e['id']}/documents/{doc['id']}")
    assert dl.status_code == 200 and dl.data == b"hello"
    assert team["user"].delete(f"/api/equipment/{e['id']}/documents/{doc['id']}").status_code == 403


def test_dashboard_counts_from_db(admin, team, site):
    empty = team["user"].get("/api/dashboard").get_json()
    assert empty["totals"]["equipment"] == 0 and empty["totals"]["sites"] == 1
    for code in ("PE", "PE", "ROUTER", "SWITCH", "SERVER"):
        admin.post("/api/equipment", json={"name": f"{code}-{_n()}", "site_id": site["id"],
                                           "equipment_type_id": type_id(admin, code)})
    d = team["manager"].get("/api/dashboard").get_json()
    assert d["totals"] == d["totals"] | {"equipment": 5, "pe": 2, "routers_switches": 2, "servers": 1}
    assert sum(s["count"] for s in d["equipment_status"]) == 5
    assert d["status_sources"] == {"manual": 5, "automatic": 0}
    s = team["user"].get("/api/search?q=PE-").get_json()
    assert len(s["equipment"]) == 2


_counter = iter(range(1000))


def _n():
    return next(_counter)
