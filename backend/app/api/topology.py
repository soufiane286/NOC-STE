"""Geographic map, network topology views, saved layouts and client tracing — all from documented data."""
from collections import defaultdict

from flask import Blueprint, jsonify, request
from sqlalchemy import func, or_

from .. import audit
from ..auth import require
from ..errors import ValidationError
from ..extensions import db
from ..graph import adjacency, path_to_core, rank
from ..models import (
    ClientAccess, Connection, Equipment, EquipmentType, Site, SiteLink, TopologyLayout,
)
from ..validation import json_body
from .clients import get_client
from .equipment import get_eq
from .sites import get_site

bp = Blueprint("topology", __name__, url_prefix="/api")

SEVERITY = {s: i for i, s in enumerate(("OPERATIONAL", "UNKNOWN", "MAINTENANCE", "DEGRADED", "DOWN"))}


@bp.get("/map")
@require("infra.view")
def map_data():
    sites = Site.query.all()
    eq_counts = defaultdict(dict)
    worst = {}
    for sid, code, status, n in (db.session.query(Equipment.site_id, EquipmentType.code, Equipment.status, func.count())
                                 .join(EquipmentType).group_by(Equipment.site_id, EquipmentType.code, Equipment.status)):
        eq_counts[sid][code] = eq_counts[sid].get(code, 0) + n
        if SEVERITY[status] > SEVERITY.get(worst.get(sid), -1):
            worst[sid] = status
    links = [{"id": l.id, "a": l.site_a_id, "b": l.site_b_id, "link_type": l.link_type, "description": l.description}
             for l in SiteLink.query.all()]
    return jsonify({
        "sites": [s.to_dict({"equipment_by_type": eq_counts.get(s.id, {}),
                             "equipment_count": sum(eq_counts.get(s.id, {}).values()),
                             "worst_equipment_status": worst.get(s.id)}) for s in sites],
        "links": links,
        "missing_coordinates": sum(1 for s in sites if s.latitude is None),
    })


def _node(e: Equipment, pos=None, external=False):
    return {
        "id": f"e{e.id}", "equipment_id": e.id, "name": e.name, "hostname": e.hostname, "type": e.equipment_type.code,
        "type_name": e.equipment_type.name, "color": e.equipment_type.color, "status": e.status,
        "status_source": e.status_source, "site": {"id": e.site.id, "code": e.site.code}, "rank": rank(e),
        "management_ip": e.management_ip, "external": external, "position": pos,
    }


def _edge(c: Connection, highlight=False):
    return {
        "id": f"c{c.id}", "connection_id": c.id, "source": f"e{c.a_equipment_id}", "target": f"e{c.b_equipment_id}",
        "source_interface": c.a_interface.name if c.a_interface else None,
        "target_interface": c.b_interface.name if c.b_interface else None,
        "kind": c.kind, "technology": c.technology, "bandwidth_mbps": c.bandwidth_mbps, "status": c.status,
        "highlight": highlight,
    }


def _auto_layout(nodes):
    """Deterministic layered layout: core devices on top, grouped by site left→right."""
    rows = defaultdict(list)
    for n in nodes:
        rows[n["rank"]].append(n)
    for r, items in rows.items():
        items.sort(key=lambda n: (n["site"]["code"], n["name"]))
        for i, n in enumerate(items):
            if not n["position"]:
                n["position"] = {"x": i * 220 + (r % 2) * 60, "y": r * 170}


def _apply_saved(view_key, nodes):
    saved = {t.equipment_id: {"x": t.x, "y": t.y} for t in TopologyLayout.query.filter_by(view_key=view_key)}
    for n in nodes:
        n["position"] = saved.get(n["equipment_id"])
    _auto_layout(nodes)
    return bool(saved)


@bp.get("/topology")
@require("infra.view")
def topology():
    mode = request.args.get("mode", "global")
    oid = request.args.get("id", type=int)
    types = [t for t in (request.args.get("types") or "").upper().split(",") if t]
    site_filter = request.args.get("site_id", type=int)
    highlight_nodes, client_nodes, client_edges = set(), [], []

    if mode == "global":
        q = Equipment.query
        if site_filter:
            q = q.filter(Equipment.site_id == site_filter)
        eqs = {e.id: e for e in q}
        conns = Connection.query.filter(Connection.a_equipment_id.in_(eqs or [0]), Connection.b_equipment_id.in_(eqs or [0])).all()
        external = set()
        view_key = f"global:{site_filter}" if site_filter else "global"
    elif mode == "site":
        site = get_site(oid)
        eqs = {e.id: e for e in Equipment.query.filter_by(site_id=site.id)}
        conns = Connection.query.filter(or_(Connection.a_equipment_id.in_(eqs or [0]), Connection.b_equipment_id.in_(eqs or [0]))).all()
        external = set()
        for c in conns:
            for eid in (c.a_equipment_id, c.b_equipment_id):
                if eid not in eqs:
                    eqs[eid] = db.session.get(Equipment, eid)
                    external.add(eid)
        view_key = f"site:{site.id}"
    elif mode == "equipment":
        center = get_eq(oid)
        adj = adjacency()
        depth = min(request.args.get("depth", 2, type=int), 4)
        ids, frontier = {center.id}, {center.id}
        for _ in range(depth):
            frontier = {nb for n in frontier for nb, _ in adj.get(n, [])} - ids
            ids |= frontier
        eqs = {e.id: e for e in Equipment.query.filter(Equipment.id.in_(ids))}
        conns = Connection.query.filter(Connection.a_equipment_id.in_(ids), Connection.b_equipment_id.in_(ids)).all()
        external = set()
        highlight_nodes = {center.id}
        view_key = f"equipment:{center.id}"
    elif mode == "client":
        client = get_client(oid)
        trace = _trace(client)
        ids = {h["equipment"]["id"] for t in trace for h in t["hops"]}
        eqs = {e.id: e for e in Equipment.query.filter(Equipment.id.in_(ids or [0]))}
        path_conn_ids = {h["link_to_next"]["connection_id"] for t in trace for h in t["hops"]
                         if h["link_to_next"] and h["link_to_next"].get("connection_id")}
        conns = Connection.query.filter(Connection.id.in_(path_conn_ids or [0])).all()
        external = set()
        highlight_nodes = ids
        for t in trace:
            if not t["hops"]:
                continue
            cid = f"a{t['access_id']}"
            client_nodes.append({"id": cid, "client": True, "name": client.name, "type": "CLIENT",
                                 "service": t["service"], "position": None, "rank": 5,
                                 "site": {"id": t["hops"][0]["equipment"]["site_id"], "code": ""}})
            client_edges.append({"id": f"ce{t['access_id']}", "source": f"e{t['hops'][0]['equipment']['id']}",
                                 "target": cid, "source_interface": t["interface"], "target_interface": None,
                                 "kind": "ACCESS", "technology": f"VLAN {t['vlan']}" if t["vlan"] else "ACCESS",
                                 "status": t["status"], "highlight": True})
        view_key = f"client:{client.id}"
    else:
        raise ValidationError({"mode": "mode must be global, site, equipment or client."})

    if types:
        eqs = {k: e for k, e in eqs.items() if e.equipment_type.code in types or k in highlight_nodes}
        conns = [c for c in conns if c.a_equipment_id in eqs and c.b_equipment_id in eqs]
    nodes = [_node(e, external=e.id in external) | {"highlight": e.id in highlight_nodes} for e in eqs.values()]
    has_saved = _apply_saved(view_key, nodes)
    for i, cn in enumerate(client_nodes):
        anchor = next((n for n in nodes if n["id"] == client_edges[i]["source"]), None)
        cn["position"] = {"x": (anchor["position"]["x"] if anchor else 0) + 40 * i, "y": (anchor["position"]["y"] if anchor else 0) + 190}
    path_ids = {c.id for c in conns} if mode == "client" else set()
    return jsonify({
        "view_key": view_key, "has_saved_layout": has_saved,
        "nodes": nodes + client_nodes,
        "edges": [_edge(c, c.id in path_ids) for c in conns] + client_edges,
    })


@bp.put("/topology/layout")
@require("network.manage")
def save_layout():
    data = json_body()
    key = str(data.get("view_key") or "")[:40]
    if not key:
        raise ValidationError({"view_key": "Required."})
    positions = data.get("positions") or []
    if data.get("reset"):
        TopologyLayout.query.filter_by(view_key=key).delete()
    existing = {t.equipment_id: t for t in TopologyLayout.query.filter_by(view_key=key)}
    for p in positions[:5000]:
        try:
            eid, x, y = int(p["equipment_id"]), float(p["x"]), float(p["y"])
        except (KeyError, TypeError, ValueError):
            continue
        if eid in existing:
            existing[eid].x, existing[eid].y = x, y
        elif db.session.get(Equipment, eid):
            db.session.add(TopologyLayout(view_key=key, equipment_id=eid, x=x, y=y))
    audit.record("SAVE_LAYOUT", "topology", None, key, {"nodes": len(positions), "reset": bool(data.get("reset"))})
    db.session.commit()
    return jsonify({"ok": True})


# ---------------------------------------------------------------- trace client

def _trace(client):
    out = []
    for acc in client.accesses.filter(ClientAccess.status != "TERMINATED").order_by(ClientAccess.id):
        hops, reached = path_to_core(acc.equipment_id)
        pe = hops[-1]["equipment"] if hops and reached else None
        backbone = []
        if pe:
            for nb, info in adjacency([pe.id]).get(pe.id, []):
                e = db.session.get(Equipment, nb)
                if e and e.equipment_type.code in ("PE", "ROUTER") and all(h["equipment"].id != e.id for h in hops):
                    backbone.append({"id": e.id, "name": e.name, "type": e.equipment_type.code,
                                     "technology": info["technology"]})
        out.append({
            "access_id": acc.id, "status": acc.status,
            "service": {"type": acc.service.service_type, "reference": acc.service.reference} if acc.service else None,
            "interface": acc.interface.name if acc.interface else None,
            "interface_id": acc.interface_id,
            "vlan": acc.vlan.vlan_id if acc.vlan else None,
            "reached_pe": reached,
            "hops": [{
                "equipment": {"id": h["equipment"].id, "name": h["equipment"].name, "type": h["equipment"].equipment_type.code,
                              "status": h["equipment"].status, "site_id": h["equipment"].site_id,
                              "site": h["equipment"].site.code},
                "link_to_next": h["link_to_next"],
            } for h in hops],
            "backbone": backbone,
        })
    return out


@bp.get("/clients/<int:cid>/trace")
@require("infra.view")
def trace_client(cid):
    c = get_client(cid)
    return jsonify({"client": {"id": c.id, "name": c.name, "reference": c.reference}, "accesses": _trace(c)})

