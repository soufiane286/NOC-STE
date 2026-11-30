"""Dashboard, global search and activity — every figure is computed from the database."""
from flask import Blueprint, g, jsonify, request
from sqlalchemy import func, or_

from ..auth import require
from ..extensions import db
from datetime import timedelta

from ..models import (
    OPERATIONAL_STATUSES, AuditLog, Client, ClientAccess, Connection, Equipment, EquipmentType, Incident, Interface,
    Location, MaintenanceRecord, Rack, Reservation, Service, Site, VlanInventory, utcnow,
)
from ..permissions import has_permission
from ..validation import paginated

bp = Blueprint("dashboard", __name__, url_prefix="/api")

INFRA_ENTITIES = ("site", "site_link", "equipment", "location", "rack", "equipment_type", "manufacturer", "interface",
                  "connection", "relationship", "subnet", "ip_address", "vlan_scope", "vlan_pool", "vlan",
                  "client", "service", "client_access", "incident", "maintenance")
TEAM_ENTITIES = ("reservation", "client", "service", "client_access", "incident", "maintenance")


@bp.get("/dashboard")
@require("infra.view")
def dashboard():
    """All figures come from the database. With ?site_id=… every figure is scoped to that site."""
    from sqlalchemy import or_

    from ..models import VlanScope, vlan_scope_sites
    from .reservations import can_review, expire_overdue

    expire_overdue()
    sid = request.args.get("site_id", type=int)
    site = db.session.get(Site, sid) if sid else None
    if sid and not site:
        from ..errors import ApiError

        raise ApiError(404, "Site not found.", "not_found")

    eq_q = Equipment.query.filter(Equipment.site_id == sid) if sid else Equipment.query
    site_q = Site.query.filter(Site.id == sid) if sid else Site.query

    tq = db.session.query(EquipmentType.id, EquipmentType.code, EquipmentType.name, EquipmentType.color, func.count(Equipment.id))
    tq = tq.outerjoin(Equipment, (Equipment.equipment_type_id == EquipmentType.id) & ((Equipment.site_id == sid) if sid else True))
    by_type = (tq.group_by(EquipmentType.id, EquipmentType.code, EquipmentType.name, EquipmentType.color, EquipmentType.sort_order)
               .order_by(EquipmentType.sort_order).all())
    type_counts = {code: c for _, code, _, _, c in by_type}

    def status_counts(q, col):
        rows = dict(q.with_entities(col, func.count()).group_by(col).all())
        return [{"status": st, "count": rows.get(st, 0)} for st in OPERATIONAL_STATUSES]

    if sid:
        # inside one site: equipment by location (room / data center)
        rows = (db.session.query(Location.id, Location.name, func.count(Equipment.id))
                .outerjoin(Equipment, Equipment.location_id == Location.id).filter(Location.site_id == sid)
                .group_by(Location.id, Location.name).order_by(func.count(Equipment.id).desc()).all())
        unplaced = eq_q.filter(Equipment.location_id.is_(None)).count()
        by_site = [{"id": sid, "code": n, "name": n, "count": c, "kind": "location"} for _, n, c in rows]
        if unplaced:
            by_site.append({"id": sid, "code": "No room", "name": "Not placed in a room", "count": unplaced, "kind": "location"})
    else:
        rows = (db.session.query(Site.id, Site.code, Site.name, func.count(Equipment.id))
                .outerjoin(Equipment, Equipment.site_id == Site.id).group_by(Site.id, Site.code, Site.name)
                .order_by(func.count(Equipment.id).desc(), Site.name).limit(12).all())
        by_site = [{"id": i, "code": c, "name": n, "count": k, "kind": "site"} for i, c, n, k in rows]

    total_eq = eq_q.count()
    manual_eq = eq_q.filter(Equipment.status_source == "MANUAL").count()

    pq = db.session.query(Interface.allocation_status, func.count())
    if sid:
        pq = pq.join(Equipment, Interface.equipment_id == Equipment.id).filter(Equipment.site_id == sid)
    ports = dict(pq.group_by(Interface.allocation_status).all())

    vq = db.session.query(VlanInventory.status, func.count())
    if sid:
        scope_ids = [x for (x,) in db.session.query(VlanScope.id).outerjoin(Equipment, VlanScope.equipment_id == Equipment.id)
                     .filter(or_(VlanScope.site_id == sid, Equipment.site_id == sid,
                                 VlanScope.id.in_(db.session.query(vlan_scope_sites.c.scope_id).filter(vlan_scope_sites.c.site_id == sid))))]
        vq = vq.filter(VlanInventory.scope_id.in_(scope_ids or [0]))
    vlans = dict(vq.group_by(VlanInventory.status).all())

    acc_q = ClientAccess.query.filter(ClientAccess.status == "ACTIVE")
    if sid:
        acc_q = acc_q.filter(ClientAccess.site_id == sid)
    sq = (db.session.query(Service.service_type, func.count(ClientAccess.id)).join(ClientAccess, ClientAccess.service_id == Service.id)
          .filter(ClientAccess.status == "ACTIVE"))
    if sid:
        sq = sq.filter(ClientAccess.site_id == sid)
    svc_dist = dict(sq.group_by(Service.service_type).all())
    clients = (db.session.query(func.count(func.distinct(ClientAccess.client_id))).filter(ClientAccess.site_id == sid,
               ClientAccess.status != "TERMINATED").scalar() if sid else Client.query.count())

    open_res = Reservation.query.filter(Reservation.status.in_(("PENDING_APPROVAL", "CORRECTION_REQUESTED", "RESERVED")))
    inc_q = Incident.query.filter(Incident.status.in_(("OPEN", "IN_PROGRESS")))
    if sid:
        open_res = open_res.filter(Reservation.site_id == sid)
        inc_q = inc_q.filter(Incident.site_id == sid)

    now = utcnow()
    alerts = []
    for e in eq_q.filter(Equipment.status.in_(("DOWN", "DEGRADED"))).order_by(Equipment.status.desc()).limit(10):
        alerts.append({"level": "critical" if e.status == "DOWN" else "warning", "kind": "equipment_status",
                       "text": f"{e.name} ({e.site.code}) reported {e.status.lower()}", "link": f"/equipment/{e.id}", "source": e.status_source})
    for i in inc_q.filter(Incident.priority == "P1").limit(10):
        alerts.append({"level": "critical", "kind": "incident", "text": f"P1 incident open: {i.title}", "link": f"/incidents/{i.id}"})
    for r in open_res.filter(Reservation.expires_at < now + timedelta(hours=48)).limit(10):
        alerts.append({"level": "warning", "kind": "reservation_expiry", "text": f"{r.reference} expires {r.expires_at:%Y-%m-%d %H:%M} UTC",
                       "link": f"/reservations/{r.id}"})
    soon60 = (now + timedelta(days=60)).date()
    for e in eq_q.filter(Equipment.warranty_expiration.isnot(None), Equipment.warranty_expiration < soon60,
                         Equipment.warranty_expiration >= now.date()).limit(10):
        alerts.append({"level": "info", "kind": "warranty", "text": f"Warranty of {e.name} ends {e.warranty_expiration}", "link": f"/equipment/{e.id}"})
    for e in eq_q.filter(Equipment.support_expiration.isnot(None), Equipment.support_expiration < (now + timedelta(days=90)).date()).limit(10):
        past = e.support_expiration < now.date()
        alerts.append({"level": "warning" if past else "info", "kind": "vendor_support",
                       "text": f"Vendor support of {e.name} {'ended' if past else 'ends'} {e.support_expiration}", "link": f"/equipment/{e.id}"})
    mq = MaintenanceRecord.query.filter(MaintenanceRecord.status == "SCHEDULED", MaintenanceRecord.scheduled_start.isnot(None),
                                        MaintenanceRecord.scheduled_start.between(now, now + timedelta(days=7)))
    if sid:
        mq = mq.filter(MaintenanceRecord.site_id == sid)
    for m in mq.limit(10):
        alerts.append({"level": "info", "kind": "maintenance", "text": f"Maintenance {m.scheduled_start:%Y-%m-%d}: {m.title}", "link": "/incidents?tab=maintenance"})

    rr = Reservation.query
    if g.user.role_code == "USER":
        rr = rr.filter_by(submitted_by_id=g.user.id)
    if sid:
        rr = rr.filter(Reservation.site_id == sid)
    recent_res = rr.order_by(Reservation.submitted_at.desc()).limit(8).all()
    pq2 = Reservation.query.filter_by(status="PENDING_APPROVAL")
    if sid:
        pq2 = pq2.filter(Reservation.site_id == sid)
    pending = [r for r in pq2.order_by(Reservation.submitted_at) if can_review(r)]

    aq = AuditLog.query.filter(AuditLog.entity_type.in_(INFRA_ENTITIES))
    if sid:
        eq_ids = [i for (i,) in eq_q.with_entities(Equipment.id)]
        aq = aq.filter(or_((AuditLog.entity_type == "site") & (AuditLog.entity_id == sid),
                           (AuditLog.entity_type == "equipment") & (AuditLog.entity_id.in_(eq_ids or [0]))))
    recent = aq.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(10).all()

    loc_q = Location.query.filter(Location.site_id == sid) if sid else Location.query
    rack_q = Rack.query.join(Location).filter(Location.site_id == sid) if sid else Rack.query
    link_q = Connection.query
    if sid:
        ids = [i for (i,) in eq_q.with_entities(Equipment.id)] or [0]
        link_q = link_q.filter(or_(Connection.a_equipment_id.in_(ids), Connection.b_equipment_id.in_(ids)))

    return jsonify({
        "scope": {"site": {"id": site.id, "code": site.code, "name": site.name} if site else None,
                  "generated_at": now.isoformat() + "Z"},
        "totals": {
            "sites": site_q.count(),
            "equipment": total_eq,
            "pe": type_counts.get("PE", 0), "agg": type_counts.get("AGG", 0), "itn": type_counts.get("ITN", 0),
            "rax": type_counts.get("RAX", 0),
            "routers_switches": type_counts.get("ROUTER", 0) + type_counts.get("SWITCH", 0),
            "servers": type_counts.get("SERVER", 0),
            "locations": loc_q.count(), "racks": rack_q.count(),
            "sites_without_coordinates": site_q.filter(Site.latitude.is_(None)).count(),
            "clients": clients,
            "active_connections": acc_q.count(),
            "network_links": link_q.count(),
            "interfaces": sum(ports.values()),
            "free_ports": ports.get("FREE", 0), "reserved_ports": ports.get("RESERVED", 0),
            "assigned_ports": ports.get("ASSIGNED", 0), "ports_need_validation": ports.get("NEEDS_VALIDATION", 0),
            "available_vlans": vlans.get("AVAILABLE", 0), "vlans_total": sum(vlans.values()),
            "active_reservations": open_res.count(),
            "open_incidents": inc_q.count(),
            "pending_approvals_for_me": len(pending),
        },
        "port_utilisation": [{"status": k, "count": ports.get(k, 0)} for k in ("FREE", "RESERVED", "ASSIGNED", "OUT_OF_SERVICE", "NEEDS_VALIDATION")],
        "vlan_utilisation": [{"status": k, "count": vlans.get(k, 0)} for k in ("AVAILABLE", "RESERVED", "ASSIGNED", "OUT_OF_SERVICE", "NEEDS_VALIDATION")],
        "client_distribution": [{"service_type": k, "count": v} for k, v in sorted(svc_dist.items())],
        "alerts": alerts,
        "recent_reservations": [r.to_dict() for r in recent_res],
        "pending_approvals": [r.to_dict() for r in pending[:8]],
        "equipment_by_type": [{"id": i, "code": code, "name": name, "color": color, "count": c} for i, code, name, color, c in by_type],
        "equipment_by_site": by_site,
        "equipment_status": status_counts(eq_q, Equipment.status),
        "site_status": status_counts(site_q, Site.status),
        "status_sources": {"manual": manual_eq, "automatic": total_eq - manual_eq},
        "recent_activity": [a.to_dict() for a in recent],
    })


@bp.get("/search")
@require("infra.view")
def search():
    s = request.args.get("q", "").strip()
    if len(s) < 1 or (len(s) < 2 and not s.isdigit()):
        return jsonify({"sites": [], "equipment": [], "interfaces": [], "vlans": [], "clients": [], "services": []})
    like = f"%{s}%"
    sites = Site.query.filter(or_(Site.name.ilike(like), Site.code.ilike(like), Site.city.ilike(like))) \
        .order_by(Site.name).limit(8).all()
    eq = Equipment.query.filter(or_(
        Equipment.name.ilike(like), Equipment.hostname.ilike(like), Equipment.management_ip.ilike(like),
        Equipment.serial_number.ilike(like), Equipment.asset_ref.ilike(like),
    )).order_by(Equipment.name).limit(8).all()

    def eq_match(e):
        for field in ("hostname", "management_ip", "serial_number", "asset_ref"):
            val = getattr(e, field)
            if val and s.lower() in val.lower():
                return field, val
        return "name", e.name

    ifaces = Interface.query.join(Equipment).filter(or_(Interface.name.ilike(like), Interface.description.ilike(like))) \
        .order_by(Equipment.name, Interface.name).limit(6).all() if len(s) >= 2 else []
    vlan_q = VlanInventory.query.filter(VlanInventory.vlan_id == int(s)) if s.isdigit() and int(s) <= 4094 \
        else VlanInventory.query.filter(VlanInventory.name.ilike(like))
    vlans = vlan_q.limit(8).all()
    clients = Client.query.filter(or_(Client.name.ilike(like), Client.reference.ilike(like))).order_by(Client.name).limit(6).all()
    services = Service.query.filter(or_(Service.reference.ilike(like), Service.name.ilike(like))).limit(6).all()
    return jsonify({
        "interfaces": [{"id": i.id, "name": i.name, "equipment_id": i.equipment_id, "equipment": i.equipment.name,
                        "allocation_status": i.allocation_status} for i in ifaces],
        "vlans": [{"id": v.id, "vlan_id": v.vlan_id, "name": v.name, "scope": v.scope.name, "scope_id": v.scope_id,
                   "status": v.status} for v in vlans],
        "clients": [{"id": c.id, "name": c.name, "reference": c.reference} for c in clients],
        "services": [{"id": x.id, "reference": x.reference, "service_type": x.service_type, "client_id": x.client_id,
                      "client": x.client.name} for x in services],
        "sites": [{"id": x.id, "name": x.name, "code": x.code, "city": x.city, "status": x.status} for x in sites],
        "equipment": [
            {"id": e.id, "name": e.name, "type": e.equipment_type.code, "site": e.site.code, "status": e.status,
             "match_field": eq_match(e)[0], "match_value": eq_match(e)[1]}
            for e in eq
        ],
    })


@bp.get("/activity")
@require("infra.view")
def activity():
    """Entity history is visible to everyone for infrastructure records; the full log is Administrator-only."""
    q = AuditLog.query
    etype = request.args.get("entity_type")
    eid = request.args.get("entity_id", type=int)
    full = has_permission(g.user.role_code, "audit.view_all")
    team = has_permission(g.user.role_code, "audit.view_team") and request.args.get("scope") == "team"
    if team and not full:
        q = q.filter(AuditLog.entity_type.in_(TEAM_ENTITIES))
    elif not full:
        if etype not in INFRA_ENTITIES or eid is None:
            from ..errors import ApiError

            raise ApiError(403, "Only the Administrator can view the full audit log.", "forbidden")
    if etype:
        q = q.filter(AuditLog.entity_type == etype)
    if eid is not None:
        q = q.filter(AuditLog.entity_id == eid)
    if full or team:
        if uid := request.args.get("user_id", type=int):
            q = q.filter(AuditLog.user_id == uid)
        if action := request.args.get("action"):
            q = q.filter(AuditLog.action == action)
        if s := request.args.get("q", "").strip():
            q = q.filter(or_(AuditLog.entity_label.ilike(f"%{s}%"), AuditLog.username.ilike(f"%{s}%")))
    return jsonify(paginated(q.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()), lambda a: a.to_dict()))


@bp.get("/health")
def health():
    db.session.execute(db.text("SELECT 1"))
    return jsonify({"ok": True})
