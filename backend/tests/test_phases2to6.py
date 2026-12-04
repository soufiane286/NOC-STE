import io

import pytest

from .conftest import PW, login, type_id


@pytest.fixture()
def net(admin, site):
    """A small documented network: PE ← AGG ← ITN at one site, plus VLAN scope and a client pool."""
    def eq(name, code):
        r = admin.post("/api/equipment", json={"name": name, "site_id": site["id"], "equipment_type_id": type_id(admin, code)})
        assert r.status_code == 201, r.get_json()
        return r.get_json()
    pe, agg, itn = eq("PE1", "PE"), eq("AGG1", "AGG"), eq("ITN1", "ITN")
    for e in (pe, agg, itn):
        r = admin.post(f"/api/equipment/{e['id']}/interfaces/bulk",
                       json={"prefix": "Gi0/0/", "start": 0, "end": 3, "if_type": "GIGABIT_ETHERNET", "speed_mbps": 1000})
        assert r.status_code == 201, r.get_json()
    ifs = {e["name"]: admin.get(f"/api/equipment/{e['id']}/interfaces").get_json()["items"] for e in (pe, agg, itn)}
    c1 = admin.post("/api/connections", json={"a_equipment_id": itn["id"], "a_interface_id": ifs["ITN1"][0]["id"],
                                              "b_equipment_id": agg["id"], "b_interface_id": ifs["AGG1"][0]["id"],
                                              "kind": "PHYSICAL", "technology": "FIBER"})
    assert c1.status_code == 201, c1.get_json()
    c2 = admin.post("/api/connections", json={"a_equipment_id": agg["id"], "a_interface_id": ifs["AGG1"][1]["id"],
                                              "b_equipment_id": pe["id"], "b_interface_id": ifs["PE1"][0]["id"],
                                              "kind": "PHYSICAL", "technology": "FIBER"})
    assert c2.status_code == 201
    scope = admin.post("/api/vlan-scopes", json={"name": "PE1 space", "scope_type": "PE", "equipment_id": pe["id"],
                                                 "reuse_policy": "EXCLUSIVE"}).get_json()
    pool = admin.post(f"/api/vlan-scopes/{scope['id']}/pools", json={"name": "clients", "range_start": 100, "range_end": 109})
    assert pool.get_json()["created"] == 10
    sub = admin.post("/api/subnets", json={"cidr": "198.51.100.0/29", "is_pool": True, "gateway": "198.51.100.1"}).get_json()
    vlans = admin.get(f"/api/vlans?scope_id={scope['id']}").get_json()["items"]
    return {"pe": pe, "agg": agg, "itn": itn, "ifs": ifs, "scope": scope, "vlans": vlans, "subnet": sub, "site": site}


def req(n, client_ref="C-001", iface=1, vlan=0, ip=None, **extra):
    body = {"new_client": {"name": "ACME", "reference": client_ref}, "service_type": "ETHERNET_ACCESS",
            "site_id": n["site"]["id"], "equipment_id": n["itn"]["id"], "interface_id": n["ifs"]["ITN1"][iface]["id"],
            "vlan_scope_id": n["scope"]["id"], "vlan_inventory_id": n["vlans"][vlan]["id"], "bandwidth_mbps": 100}
    if ip:
        body |= {"ip_subnet_id": n["subnet"]["id"], "ip_address": ip}
    return body | extra


# ---------------- phase 2

def test_interfaces_rules(admin, team, net):
    e = net["itn"]
    assert admin.post(f"/api/equipment/{e['id']}/interfaces", json={"name": "Gi0/0/0", "if_type": "SFP"}).status_code == 422
    bulk = admin.post(f"/api/equipment/{e['id']}/interfaces/bulk", json={"prefix": "Gi0/0/", "start": 2, "end": 5, "if_type": "SFP"})
    assert bulk.status_code == 422  # overlaps existing names
    i = net["ifs"]["ITN1"][2]
    assert admin.put(f"/api/interfaces/{i['id']}", json={"allocation_status": "ASSIGNED", "row_version": i["row_version"]}).status_code == 422
    assert team["user"].post(f"/api/equipment/{e['id']}/interfaces", json={"name": "x", "if_type": "SFP"}).status_code == 403
    listing = admin.get(f"/api/equipment/{net['agg']['id']}/interfaces").get_json()
    assert len(listing["items"][0]["connections"]) == 1  # cabled to ITN


def test_connection_port_cannot_be_cabled_twice(admin, net):
    r = admin.post("/api/connections", json={"a_equipment_id": net["pe"]["id"], "a_interface_id": net["ifs"]["PE1"][0]["id"],
                                             "b_equipment_id": net["itn"]["id"], "kind": "PHYSICAL", "technology": "FIBER"})
    assert r.status_code == 422


def test_ipam(admin, net):
    sid = net["subnet"]["id"]
    assert admin.post("/api/subnets", json={"cidr": "198.51.100.4/24"}).status_code == 422  # host bits
    assert admin.post("/api/subnets", json={"cidr": "198.51.100.0/29"}).status_code == 422  # duplicate
    child = admin.post("/api/subnets", json={"cidr": "198.51.100.0/30"}).get_json()
    assert child["parent_id"] == sid
    a = admin.post("/api/ip-addresses", json={"address": "198.51.100.2", "equipment_id": net["pe"]["id"]})
    assert a.status_code == 201 and a.get_json()["subnet_id"] == child["id"]
    dup = admin.post("/api/ip-addresses", json={"address": "198.51.100.2"})
    assert dup.status_code == 422 and "Duplicate" in dup.get_json()["error"]["fields"]["address"]
    d = admin.get(f"/api/subnets/{sid}").get_json()
    assert d["used"] == 2 and d["size"] == 6 and d["grid"][1]["state"] == "GATEWAY"
    assert d["next_free"][0] == "198.51.100.3"


def test_vlan_scope_reuse_across_scopes(admin, net):
    other = admin.post("/api/vlan-scopes", json={"name": "Site space", "scope_type": "SITE", "site_id": net["site"]["id"],
                                                 "reuse_policy": "EXCLUSIVE"}).get_json()
    assert admin.post(f"/api/vlan-scopes/{other['id']}/vlans", json={"vlan_id": 100}).status_code == 201  # same ID, other scope
    assert admin.post(f"/api/vlan-scopes/{other['id']}/vlans", json={"vlan_id": 100}).status_code == 422
    comp = admin.get(f"/api/vlan-scopes/compatible?equipment_id={net['itn']['id']}").get_json()
    assert {c["name"] for c in comp} == {"PE1 space", "Site space"}  # PE reached through documented links


# ---------------- phase 3

def test_user_submission_flow_and_authority(client, admin, team, net):
    usr, mgr = team["user"], team["manager"]
    r = usr.post("/api/reservations", json=req(net, ip="198.51.100.3"))
    assert r.status_code == 201, r.get_json()
    res = r.get_json()
    assert res["status"] == "PENDING_APPROVAL" and res["reference"].startswith("RSV-")
    iface = admin.get(f"/api/equipment/{net['itn']['id']}/interfaces").get_json()["items"][1]
    assert iface["allocation_status"] == "RESERVED"
    # same port / same VLAN / same IP cannot be held twice
    clash = mgr.post("/api/reservations", json=req(net, client_ref="C-002"))
    assert clash.status_code == 422 and {"interface_id", "vlan_inventory_id"} <= set(clash.get_json()["error"]["fields"])
    clash_ip = mgr.post("/api/reservations", json=req(net, client_ref="C-003", iface=2, vlan=1, ip="198.51.100.3"))
    assert clash_ip.status_code == 422 and "ip_address" in clash_ip.get_json()["error"]["fields"]
    # user cannot approve; manager can (user submission)
    assert usr.post(f"/api/reservations/{res['id']}/approve").status_code == 403
    assert mgr.get("/api/approvals").get_json()["total"] == 1
    ok = mgr.post(f"/api/reservations/{res['id']}/approve", json={"note": "fine"})
    assert ok.status_code == 200 and ok.get_json()["status"] == "ASSIGNED"
    # the first decision wins
    assert admin.post(f"/api/reservations/{res['id']}/approve").status_code == 409
    acc = admin.get(f"/api/client-accesses/{ok.get_json()['client_access_id']}").get_json()
    assert acc["interface"]["name"] == "Gi0/0/1" and acc["vlan"]["vlan_id"] == 100
    assert acc["ip_addresses"][0]["address"] == "198.51.100.3"
    iface = admin.get(f"/api/equipment/{net['itn']['id']}/interfaces").get_json()["items"][1]
    assert iface["allocation_status"] == "ASSIGNED" and iface["client"]["name"] == "ACME"
    # notifications
    notes = usr.get("/api/notifications").get_json()
    assert notes["unread"] >= 1 and any("approved" in n["title"] for n in notes["items"])


def test_manager_submission_needs_admin(admin, team, net):
    mgr = team["manager"]
    res = mgr.post("/api/reservations", json=req(net)).get_json()
    assert mgr.post(f"/api/reservations/{res['id']}/approve").status_code == 403  # own submission
    assert mgr.get("/api/approvals").get_json()["total"] == 0
    assert admin.get("/api/approvals").get_json()["total"] == 1


def test_reject_releases_and_requires_reason(admin, team, net):
    res = team["user"].post("/api/reservations", json=req(net, ip="198.51.100.4")).get_json()
    assert admin.post(f"/api/reservations/{res['id']}/reject", json={}).status_code == 422
    r = admin.post(f"/api/reservations/{res['id']}/reject", json={"note": "wrong port"})
    assert r.get_json()["status"] == "REJECTED"
    iface = admin.get(f"/api/equipment/{net['itn']['id']}/interfaces").get_json()["items"][1]
    vlan = admin.get(f"/api/vlans?scope_id={net['scope']['id']}").get_json()["items"][0]
    assert iface["allocation_status"] == "FREE" and vlan["status"] == "AVAILABLE"
    assert admin.get("/api/ip-addresses?q=198.51.100.4").get_json()["total"] == 0
    again = team["manager"].post("/api/reservations", json=req(net, client_ref="C-9", ip="198.51.100.4"))
    assert again.status_code == 201


def test_correction_cycle(admin, team, net):
    usr = team["user"]
    res = usr.post("/api/reservations", json=req(net)).get_json()
    assert admin.post(f"/api/reservations/{res['id']}/request-correction", json={"note": "use port 2"}).status_code == 200
    edited = usr.put(f"/api/reservations/{res['id']}", json=req(net, iface=2))
    assert edited.status_code == 200 and edited.get_json()["status"] == "PENDING_APPROVAL"
    items = admin.get(f"/api/equipment/{net['itn']['id']}/interfaces").get_json()["items"]
    assert items[1]["allocation_status"] == "FREE" and items[2]["allocation_status"] == "RESERVED"
    hist = [h["action"] for h in edited.get_json()["history"]]
    assert hist == ["SUBMITTED", "CORRECTION_REQUESTED", "RESUBMITTED"]
    # users see only their own submissions
    other = team["manager"].post("/api/reservations", json=req(net, client_ref="C-7", iface=3, vlan=4)).get_json()
    assert usr.get(f"/api/reservations/{other['id']}").status_code == 403


def test_admin_direct_assignment_and_change_request(admin, team, net):
    res = admin.post("/api/reservations", json=req(net)).get_json()
    assert res["status"] == "ASSIGNED"
    acc_id = res["client_access_id"]
    usr = team["user"]
    cr = usr.post(f"/api/client-accesses/{acc_id}/change-requests",
                  json={"interface_id": net["ifs"]["ITN1"][3]["id"], "bandwidth_mbps": 200})
    assert cr.status_code == 201, cr.get_json()
    cr = cr.get_json()
    assert cr["kind"] == "CHANGE" and cr["previous_values"]["interface"] == "Gi0/0/1"
    acc = admin.get(f"/api/client-accesses/{acc_id}").get_json()
    assert acc["interface"]["name"] == "Gi0/0/1" and acc["bandwidth_mbps"] == 100  # unchanged until approval
    assert admin.post(f"/api/reservations/{cr['id']}/approve").status_code == 200
    acc = admin.get(f"/api/client-accesses/{acc_id}").get_json()
    assert acc["interface"]["name"] == "Gi0/0/3" and acc["bandwidth_mbps"] == 200
    items = admin.get(f"/api/equipment/{net['itn']['id']}/interfaces").get_json()["items"]
    assert items[1]["allocation_status"] == "FREE" and items[3]["allocation_status"] == "ASSIGNED"
    term = admin.post(f"/api/client-accesses/{acc_id}/change-requests", json={"terminate": True}).get_json()
    assert term["status"] == "ASSIGNED"
    acc = admin.get(f"/api/client-accesses/{acc_id}").get_json()
    assert acc["status"] == "TERMINATED"
    vlan = admin.get(f"/api/vlans?scope_id={net['scope']['id']}").get_json()["items"][0]
    assert vlan["status"] == "AVAILABLE"


def test_expiry_releases(admin, team, net, app):
    from datetime import timedelta

    from app.extensions import db
    from app.models import Reservation, utcnow

    res = team["user"].post("/api/reservations", json=req(net)).get_json()
    r = db.session.get(Reservation, res["id"])
    r.expires_at = utcnow() - timedelta(minutes=1)
    db.session.commit()
    assert admin.get(f"/api/reservations/{res['id']}").get_json()["status"] == "PENDING_APPROVAL"
    admin.get("/api/reservations")  # triggers expiry
    assert admin.get(f"/api/reservations/{res['id']}").get_json()["status"] == "EXPIRED"
    assert admin.get(f"/api/equipment/{net['itn']['id']}/interfaces").get_json()["items"][1]["allocation_status"] == "FREE"


def test_uplink_port_not_reservable(admin, team, net):
    r = team["user"].post("/api/reservations", json=req(net, iface=0))  # Gi0/0/0 is cabled to AGG1
    assert r.status_code == 422 and "infrastructure link" in r.get_json()["error"]["fields"]["interface_id"]


def test_needs_validation_port_not_reservable(admin, team, net):
    i = net["ifs"]["ITN1"][2]
    admin.put(f"/api/interfaces/{i['id']}", json={"allocation_status": "NEEDS_VALIDATION", "row_version": i["row_version"]})
    r = team["user"].post("/api/reservations", json=req(net, iface=2))
    assert r.status_code == 422 and "interface_id" in r.get_json()["error"]["fields"]


def test_services_kept_separate(admin, team, net):
    c = admin.post("/api/clients", json={"name": "Bank", "reference": "bk-1"}).get_json()
    assert c["reference"] == "BK-1"
    pri = admin.post(f"/api/clients/{c['id']}/services", json={"service_type": "PRI", "reference": "nd-100",
                                                                "pri": {"channels": 30, "number_range": "100-199"},
                                                                "vpls": {"vpls_name": "ignored"}}).get_json()
    assert pri["pri"]["channels"] == 30 and pri["vpls"] is None
    assert team["user"].post(f"/api/clients/{c['id']}/services", json={"service_type": "VPLS", "reference": "x"}).status_code == 403
    assert team["manager"].post(f"/api/clients/{c['id']}/services", json={"service_type": "VPLS", "reference": "v-1",
                                                                          "vpls": {"vpls_id": "4001"}}).status_code == 201


# ---------------- phase 4

def test_topology_and_trace(admin, team, net):
    topo = team["user"].get("/api/topology?mode=global").get_json()
    assert len(topo["nodes"]) == 3 and len(topo["edges"]) == 2
    site_topo = admin.get(f"/api/topology?mode=site&id={net['site']['id']}").get_json()
    assert all(n["position"] for n in site_topo["nodes"])
    assert team["user"].put("/api/topology/layout", json={"view_key": "global", "positions": []}).status_code == 403
    assert admin.put("/api/topology/layout", json={"view_key": "global", "positions": [
        {"equipment_id": net["pe"]["id"], "x": 5, "y": 7}]}).status_code == 200
    topo = admin.get("/api/topology?mode=global").get_json()
    assert next(n for n in topo["nodes"] if n["equipment_id"] == net["pe"]["id"])["position"] == {"x": 5, "y": 7}
    res = admin.post("/api/reservations", json=req(net)).get_json()
    tr = admin.get(f"/api/clients/{res['client']['id']}/trace").get_json()["accesses"][0]
    assert [h["equipment"]["name"] for h in tr["hops"]] == ["ITN1", "AGG1", "PE1"] and tr["reached_pe"]
    assert tr["hops"][0]["link_to_next"]["from_interface"] == "Gi0/0/0"
    ct = admin.get(f"/api/topology?mode=client&id={res['client']['id']}").get_json()
    assert any(n.get("client") for n in ct["nodes"])
    m = admin.get("/api/map").get_json()
    assert m["sites"][0]["equipment_count"] == 3


# ---------------- phase 5

def test_legacy_import_staging(admin, site):
    csv_data = ("Site code;Nom;Ville\nNEW1;New site;Town\nCEN01;Dup;X\nNEW1;Again;Y\n;Missing code;Z\n").encode()
    r = admin.c.post("/api/imports", headers=admin.h, content_type="multipart/form-data",
                     data={"entity_type": "sites", "file": (io.BytesIO(csv_data), "sites.csv")})
    assert r.status_code == 201, r.get_json()
    b = r.get_json()
    assert b["counts"] == {"VALID": 1, "DUPLICATE": 2, "ERROR": 1}
    recs = admin.get(f"/api/imports/{b['id']}/records?status=ERROR").get_json()["items"]
    fix = admin.patch(f"/api/imports/{b['id']}/records/{recs[0]['id']}", json={"overrides": {"code": "NEW2"}})
    assert fix.get_json()["status"] == "VALID" and fix.get_json()["raw"]["Site code"] == ""  # original kept
    done = admin.post(f"/api/imports/{b['id']}/commit", json={}).get_json()
    assert done["imported"] == 2
    assert admin.get("/api/sites?q=NEW").get_json()["total"] == 2


def test_imported_ports_need_validation(admin, site):
    admin.post("/api/equipment", json={"name": "SW-A", "site_id": site["id"], "equipment_type_id": type_id(admin, "SWITCH")})
    data = b"device,port,status\nsw-a,Gi1,free\nSW-A,Gi2,out of service\nSW-X,Gi1,\n"
    b = admin.c.post("/api/imports", headers=admin.h, content_type="multipart/form-data",
                     data={"entity_type": "interfaces", "file": (io.BytesIO(data), "ports.csv")}).get_json()
    assert b["counts"].get("ERROR") == 1
    admin.post(f"/api/imports/{b['id']}/commit", json={})
    eq = admin.get("/api/equipment?q=SW-A").get_json()["items"][0]
    ports = {p["name"]: p["allocation_status"] for p in admin.get(f"/api/equipment/{eq['id']}/interfaces").get_json()["items"]}
    assert ports == {"Gi1": "NEEDS_VALIDATION", "Gi2": "OUT_OF_SERVICE"}
    rep = admin.get(f"/api/imports/{b['id']}/report")
    assert rep.status_code == 200 and b"Unknown equipment" in rep.data


def test_excel_import_requires_sheet_choice(admin):
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.append(["reference", "name"])
    wb.active.append(["CL1", "Client one"])
    wb.create_sheet("Other")
    buf = io.BytesIO()
    wb.save(buf)
    r = admin.c.post("/api/imports", headers=admin.h, content_type="multipart/form-data",
                     data={"entity_type": "clients", "file": (io.BytesIO(buf.getvalue()), "c.xlsx")}).get_json()
    assert r["needs_sheet"] and r["sheets"] == ["Sheet", "Other"]
    r = admin.c.post("/api/imports", headers=admin.h, content_type="multipart/form-data",
                     data={"entity_type": "clients", "sheet": "Sheet", "file": (io.BytesIO(buf.getvalue()), "c.xlsx")}).get_json()
    assert r["counts"] == {"VALID": 1} and r["source_sheet"] == "Sheet"


# ---------------- phase 6

def test_incidents_and_maintenance(admin, team, net):
    usr, mgr = team["user"], team["manager"]
    inc = usr.post("/api/incidents", json={"title": "Fibre cut", "priority": "P1", "equipment_id": net["agg"]["id"]}).get_json()
    assert inc["site"]["id"] == net["site"]["id"] and inc["reference"].startswith("INC-")
    assert usr.put(f"/api/incidents/{inc['id']}", json={"status": "RESOLVED"}).status_code == 403
    assert mgr.put(f"/api/incidents/{inc['id']}", json={"status": "RESOLVED"}).status_code == 422  # needs resolution
    assert mgr.put(f"/api/incidents/{inc['id']}", json={"status": "RESOLVED", "resolution": "spliced"}).get_json()["resolved_at"]
    assert usr.post(f"/api/incidents/{inc['id']}/comments", json={"body": "thanks"}).status_code == 201
    m = mgr.post("/api/maintenance", json={"title": "PE upgrade", "kind": "UPGRADE", "equipment_id": net["pe"]["id"],
                                           "scheduled_start": "2030-01-01T02:00", "scheduled_end": "2030-01-01T01:00"})
    assert m.status_code == 422
    dash = admin.get("/api/dashboard").get_json()
    assert dash["totals"]["interfaces"] == 12 and dash["totals"]["available_vlans"] == 10
    assert dash["totals"]["open_incidents"] == 0


def test_reports_and_exports(admin, team, net):
    admin.post("/api/reservations", json=req(net))
    assert team["user"].get("/api/reports").status_code == 403
    cat = team["manager"].get("/api/reports").get_json()
    assert len(cat) == 12
    for rep in cat:
        r = team["manager"].get(f"/api/reports/{rep['id']}")
        assert r.status_code == 200, rep["id"]
    ports = admin.get("/api/reports/port_utilisation").get_json()
    itn = next(r for r in ports["rows"] if r[1] == "ITN1")
    assert itn[2] == 4 and itn[5] == 1
    assert admin.get("/api/reports/client_accesses?format=csv").data.startswith("﻿".encode() + b"Client")
    x = admin.get("/api/reports/vlan_utilisation?format=xlsx")
    assert x.status_code == 200 and x.data[:2] == b"PK"
    team_act = team["manager"].get("/api/activity?scope=team").get_json()
    assert team_act["total"] >= 1


def test_global_search_more_entities(admin, net):
    admin.post("/api/reservations", json=req(net))
    s = admin.get("/api/search?q=100").get_json()
    assert s["vlans"] and s["vlans"][0]["vlan_id"] == 100
    s = admin.get("/api/search?q=acme").get_json()
    assert s["clients"][0]["name"] == "ACME"
    s = admin.get("/api/search?q=Gi0/0/3").get_json()
    assert len(s["interfaces"]) == 3


def test_equipment_with_access_cannot_be_deleted(admin, net):
    admin.post("/api/reservations", json=req(net))
    assert admin.delete(f"/api/equipment/{net['itn']['id']}").status_code == 409
    assert admin.delete(f"/api/sites/{net['site']['id']}").status_code == 409


_ = (PW, login)


# ---------------- bulk actions, emergency access, backup/restore

def test_bulk_actions(admin, team, net):
    ifs = net["ifs"]["ITN1"]
    r = admin.post("/api/bulk/interfaces", json={"action": "allocation", "value": "OUT_OF_SERVICE", "ids": [i["id"] for i in ifs]})
    body = r.get_json()
    assert len(body["done"]) == 4 and not body["failed"]
    res = team["user"].post("/api/reservations", json=req(net, iface=1)).get_json()  # fails: port now out of service
    assert "error" in res
    admin.post("/api/bulk/interfaces", json={"action": "allocation", "value": "FREE", "ids": [ifs[1]["id"], ifs[2]["id"]]})
    r1 = team["user"].post("/api/reservations", json=req(net, iface=1)).get_json()
    r2 = team["manager"].post("/api/reservations", json=req(net, client_ref="C-2", iface=2, vlan=1)).get_json()
    # held port refuses a manual change; others pass
    out = admin.post("/api/bulk/interfaces", json={"action": "allocation", "value": "NEEDS_VALIDATION", "ids": [ifs[1]["id"], ifs[3]["id"]]}).get_json()
    assert out["done"] == [ifs[3]["id"]] and out["failed"][0]["id"] == ifs[1]["id"]
    # manager may approve only the User's submission
    ap = team["manager"].post("/api/bulk/reservations", json={"action": "approve", "ids": [r1["id"], r2["id"]]}).get_json()
    assert ap["done"] == [r1["id"]] and ap["failed"][0]["id"] == r2["id"]
    assert team["user"].post("/api/bulk/equipment", json={"action": "delete", "ids": [net["pe"]["id"]]}).status_code == 403
    st = admin.post("/api/bulk/equipment", json={"action": "status", "value": "MAINTENANCE", "ids": [net["pe"]["id"], net["agg"]["id"]]}).get_json()
    assert len(st["done"]) == 2
    users = admin.get("/api/users").get_json()["items"]
    ids = [u["id"] for u in users]
    off = admin.post("/api/bulk/users", json={"action": "deactivate", "ids": ids}).get_json()
    assert len(off["done"]) == 2 and len(off["failed"]) == 1  # primary admin protected
    assert team["user"].get("/api/sites").status_code == 401


def test_emergency_admin(app, client, admin):
    runner = app.test_cli_runner()
    out = runner.invoke(args=["emergency-admin", "--hours", "2"]).output
    pw = next(l.split(":", 1)[1].strip() for l in out.splitlines() if "Password" in l)
    em = login(client, "emergency-admin", pw)
    me = em.get("/api/auth/me").get_json()["user"]
    assert me["role"] == "ADMIN" and me["is_emergency"]
    primary = next(u for u in admin.get("/api/users").get_json()["items"] if u["is_primary_admin"])
    assert em.post(f"/api/users/{primary['id']}/reset-password").status_code == 200  # recovery of the primary account
    notes = admin.get("/api/notifications")
    # primary admin's sessions were revoked by the reset; the emergency use is in the audit log
    from app.models import AuditLog
    assert AuditLog.query.filter_by(action="EMERGENCY_ACCESS").count() == 1
    assert admin.patch(f"/api/users/{me['id']}", json={"role": "USER"}).status_code in (401, 403)
    runner.invoke(args=["emergency-admin", "--disable"])
    assert em.get("/api/auth/me").status_code == 401
    _ = notes


def test_backup_restore_roundtrip(admin, team, net, app):
    import io
    import zipfile

    res = team["user"].post("/api/reservations", json=req(net, ip="198.51.100.3")).get_json()
    eq = admin.get(f"/api/equipment/{net['pe']['id']}").get_json()
    admin.c.post(f"/api/equipment/{eq['id']}/documents", headers=admin.h, content_type="multipart/form-data",
                 data={"file": (io.BytesIO(b"cfg-v1"), "pe.cfg")})
    from app.backup import schema_revision
    if schema_revision() is None:  # tests build tables without Alembic; mark a revision for the check
        from app.extensions import db
        db.session.execute(db.text("CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL)"))
        db.session.execute(db.text("INSERT INTO alembic_version VALUES ('test')"))
        db.session.commit()
    assert team["user"].get("/api/system/backup").status_code == 403
    r = admin.get("/api/system/backup")
    assert r.status_code == 200 and r.data[:2] == b"PK"
    blob = r.data
    names = zipfile.ZipFile(io.BytesIO(blob)).namelist()
    assert "manifest.json" in names and "data.json" in names and any(n.startswith("documents/") for n in names)
    # change things after the backup
    admin.delete(f"/api/equipment/{net['agg']['id']}")  # blocked? AGG has no access -> deleted
    admin.post("/api/sites", json={"name": "After", "code": "AFTER", "category": "POP"})
    assert admin.c.post("/api/system/restore", headers=admin.h, content_type="multipart/form-data",
                        data={"file": (io.BytesIO(blob), "b.noc-ste")}).status_code == 422  # missing confirmation
    bad = admin.c.post("/api/system/restore", headers=admin.h, content_type="multipart/form-data",
                       data={"confirm": "RESTORE", "file": (io.BytesIO(b"not a zip"), "x.noc-ste")})
    assert bad.status_code == 422
    ok = admin.c.post("/api/system/restore", headers=admin.h, content_type="multipart/form-data",
                      data={"confirm": "RESTORE", "file": (io.BytesIO(blob), "b.noc-ste")})
    assert ok.status_code == 200, ok.get_json()
    assert admin.get("/api/sites").status_code == 401  # everyone signs in again
    again = login(admin.c, "admin", PW + "A")
    assert again.get("/api/sites?q=AFTER").get_json()["total"] == 0
    assert again.get(f"/api/equipment/{net['agg']['id']}").status_code == 200
    r2 = again.get(f"/api/reservations/{res['id']}").get_json()
    assert r2["status"] == "PENDING_APPROVAL" and r2["ip_address"] == "198.51.100.3"
    doc = again.get(f"/api/equipment/{eq['id']}").get_json()["documents"][0]
    assert again.get(f"/api/equipment/{eq['id']}/documents/{doc['id']}").data == b"cfg-v1"


# ---------------- vendors, API tokens, MCP, dashboard scope

def test_vendors(admin, team, net):
    v = admin.post("/api/manufacturers", json={"name": "Huawei", "kind": "MANUFACTURER", "support_phone": "+354 555 0100",
                                               "support_email": "tac@example.com"})
    assert v.status_code == 201
    vid = v.get_json()["id"]
    assert admin.post("/api/manufacturers", json={"name": "Huawei"}).status_code == 422
    assert admin.put(f"/api/equipment/{net['pe']['id']}", json={"manufacturer_id": vid, "support_contract_ref": "SC-1",
                     "support_expiration": "2020-01-01", "row_version": net["pe"]["row_version"]}).status_code == 200
    d = team["user"].get(f"/api/manufacturers/{vid}").get_json()
    assert d["equipment_count"] == 1 and d["support_expiring"] == 1 and d["equipment"][0]["support_contract_ref"] == "SC-1"
    assert team["user"].post("/api/manufacturers", json={"name": "X"}).status_code == 403
    assert admin.delete(f"/api/manufacturers/{vid}").status_code == 409
    alerts = admin.get("/api/dashboard").get_json()["alerts"]
    assert any(a["kind"] == "vendor_support" for a in alerts)


def _token(api, read_only=True, name="t"):
    r = api.post("/api/auth/tokens", json={"name": name, "read_only": read_only})
    assert r.status_code == 201, r.get_json()
    return r.get_json()["token"]


def _mcp(client, token, method, params=None, rid=1):
    return client.post("/mcp", json={"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}},
                       headers={"Authorization": f"Bearer {token}"})


def test_api_tokens(client, admin, team, net):
    ro = _token(team["user"])
    h = {"Authorization": f"Bearer {ro}"}
    assert client.get("/api/sites", headers=h).status_code == 200
    assert client.post("/api/incidents", json={"title": "x", "priority": "P3"}, headers=h).status_code == 403  # read-only
    assert client.get("/api/users", headers=h).status_code == 403
    assert client.post("/api/auth/tokens", json={"name": "x"}, headers=h).status_code == 403  # no token minting via token
    rw = _token(team["user"], read_only=False, name="rw")
    assert client.post("/api/incidents", json={"title": "x", "priority": "P3"}, headers={"Authorization": f"Bearer {rw}"}).status_code == 201
    tid = next(t["id"] for t in team["user"].get("/api/auth/tokens").get_json() if t["name"] == "rw")
    assert team["user"].delete(f"/api/auth/tokens/{tid}").status_code == 204
    assert client.get("/api/sites", headers={"Authorization": f"Bearer {rw}"}).status_code == 401


def test_mcp_protocol(client, admin, team, net):
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}).status_code == 401
    tok = _token(team["user"])
    init = _mcp(client, tok, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}).get_json()
    assert init["result"]["protocolVersion"] == "2025-06-18" and init["result"]["serverInfo"]["name"] == "NOC-STE"
    assert "READ-ONLY" in init["result"]["instructions"]
    assert client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                       headers={"Authorization": f"Bearer {tok}"}).status_code == 202
    tools = _mcp(client, tok, "tools/list").get_json()["result"]["tools"]
    names = {t["name"] for t in tools}
    assert {"search", "find_free_ports", "trace_client", "submit_client_access"} <= names
    assert all(t["inputSchema"]["type"] == "object" for t in tools)
    free = _mcp(client, tok, "tools/call", {"name": "list_interfaces", "arguments": {"equipment_id": net["itn"]["id"]}}).get_json()["result"]
    assert not free["isError"] and "Gi0/0/1" in free["content"][0]["text"]
    denied = _mcp(client, tok, "tools/call", {"name": "submit_client_access", "arguments": {
        "site_id": net["site"]["id"], "equipment_id": net["itn"]["id"], "interface_id": net["ifs"]["ITN1"][1]["id"], "service_type": "ETHERNET_ACCESS"}}).get_json()["result"]
    assert denied["isError"] and "read-only" in denied["content"][0]["text"]
    rw = _token(team["user"], read_only=False, name="rw")
    sub = _mcp(client, rw, "tools/call", {"name": "submit_client_access", "arguments": {
        "site_id": net["site"]["id"], "equipment_id": net["itn"]["id"], "interface_id": net["ifs"]["ITN1"][1]["id"],
        "service_type": "ETHERNET_ACCESS", "new_client_name": "MCP Client", "new_client_reference": "MCP-1",
        "vlan_scope_id": net["scope"]["id"], "vlan_inventory_id": net["vlans"][0]["id"]}}).get_json()["result"]
    assert not sub["isError"] and sub["structuredContent"]["status"] == "PENDING_APPROVAL"
    # the role still applies: a User cannot set equipment status even with a read-write token
    st = _mcp(client, rw, "tools/call", {"name": "set_equipment_status", "arguments": {"equipment_id": net["pe"]["id"], "status": "DOWN"}}).get_json()["result"]
    assert st["isError"] and "403" in st["content"][0]["text"]
    bad = _mcp(client, tok, "tools/call", {"name": "nope", "arguments": {}}).get_json()
    assert bad["error"]["code"] == -32602
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 9, "method": "ping"}, headers={"Authorization": f"Bearer {tok}",
                       "Origin": "https://evil.example"}).status_code == 403


def test_dashboard_site_scope_and_preferences(admin, net):
    other = admin.post("/api/sites", json={"name": "Empty", "code": "EMPTY", "category": "POP"}).get_json()
    d = admin.get(f"/api/dashboard?site_id={other['id']}").get_json()
    assert d["scope"]["site"]["code"] == "EMPTY" and d["totals"]["equipment"] == 0 and d["totals"]["sites"] == 1
    full = admin.get(f"/api/dashboard?site_id={net['site']['id']}").get_json()
    assert full["totals"]["equipment"] == 3 and full["totals"]["interfaces"] == 12
    assert admin.get("/api/dashboard?site_id=99999").status_code == 404
    layout = {"dashboard": {"widgets": [{"id": "alerts", "size": 2}], "refresh": 60}}
    assert admin.put("/api/auth/preferences", json=layout).get_json()["dashboard"]["refresh"] == 60
    assert admin.get("/api/auth/preferences").get_json()["dashboard"]["widgets"][0]["id"] == "alerts"
