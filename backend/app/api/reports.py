"""Operational reports with CSV / Excel export."""
import csv
import io
from datetime import datetime

from flask import Blueprint, Response, jsonify, request
from sqlalchemy import func

from ..auth import require
from ..errors import ApiError
from ..extensions import db
from ..models import (
    AuditLog, ClientAccess, Equipment, EquipmentType, Interface, IPAddress, MaintenanceRecord, Reservation, Service,
    Site, Subnet, VlanInventory, VlanScope,
)
from .ipam import utilisation

bp = Blueprint("reports", __name__, url_prefix="/api/reports")


def _args():
    a = request.args
    def date(k):
        try:
            return datetime.fromisoformat(a[k]) if a.get(k) else None
        except ValueError:
            raise ApiError(400, f"Invalid {k}.", "bad_request")
    return {"site_id": a.get("site_id", type=int), "equipment_id": a.get("equipment_id", type=int),
            "client_id": a.get("client_id", type=int), "status": a.get("status") or None,
            "date_from": date("date_from"), "date_to": date("date_to")}


def _d(dt):
    return dt.strftime("%Y-%m-%d %H:%M") if dt else ""


def r_equipment(f):
    q = Equipment.query.join(Site).join(EquipmentType)
    if f["site_id"]:
        q = q.filter(Equipment.site_id == f["site_id"])
    if f["status"]:
        q = q.filter(Equipment.status == f["status"])
    cols = ["Site", "Name", "Hostname", "Category", "Manufacturer", "Model", "Serial", "Asset ref", "Mgmt IP",
            "Rack", "Status", "Status source", "Installed", "Warranty"]
    rows = [[e.site.code, e.name, e.hostname, e.equipment_type.code, e.manufacturer.name if e.manufacturer else "",
             e.model, e.serial_number, e.asset_ref, e.management_ip,
             f"{e.rack.name} U{e.rack_position}" if e.rack and e.rack_position else (e.rack.name if e.rack else ""),
             e.status, e.status_source, e.installation_date, e.warranty_expiration]
            for e in q.order_by(Site.code, EquipmentType.sort_order, Equipment.name)]
    return cols, rows


def r_by_category(f):
    q = db.session.query(EquipmentType.code, EquipmentType.name, Site.code, func.count(Equipment.id)) \
        .join(Equipment, Equipment.equipment_type_id == EquipmentType.id).join(Site)
    if f["site_id"]:
        q = q.filter(Equipment.site_id == f["site_id"])
    rows = [list(r) for r in q.group_by(EquipmentType.id, EquipmentType.code, EquipmentType.name, EquipmentType.sort_order, Site.id, Site.code)
                                 .order_by(EquipmentType.sort_order, Site.code)]
    return ["Category code", "Category", "Site", "Count"], rows


def r_ports(f):
    q = db.session.query(Site.code, Equipment.name, Interface.allocation_status, func.count(Interface.id)) \
        .join(Equipment, Interface.equipment_id == Equipment.id).join(Site)
    if f["site_id"]:
        q = q.filter(Equipment.site_id == f["site_id"])
    if f["equipment_id"]:
        q = q.filter(Equipment.id == f["equipment_id"])
    data = {}
    for site, eq, st, n in q.group_by(Site.code, Equipment.id, Equipment.name, Interface.allocation_status):
        data.setdefault((site, eq), {}).update({st: n})
    cols = ["Site", "Equipment", "Total", "Free", "Reserved", "Assigned", "Out of service", "Needs validation", "Utilisation %"]
    rows = []
    for (site, eq), c in sorted(data.items()):
        total = sum(c.values())
        used = c.get("RESERVED", 0) + c.get("ASSIGNED", 0)
        usable = total - c.get("OUT_OF_SERVICE", 0)
        rows.append([site, eq, total, c.get("FREE", 0), c.get("RESERVED", 0), c.get("ASSIGNED", 0), c.get("OUT_OF_SERVICE", 0),
                     c.get("NEEDS_VALIDATION", 0), round(100 * used / usable, 1) if usable else 0])
    return cols, rows


def r_vlans(f):
    data = {}
    for scope, st, n in db.session.query(VlanScope.name, VlanInventory.status, func.count(VlanInventory.id)) \
            .join(VlanInventory, VlanInventory.scope_id == VlanScope.id).group_by(VlanScope.id, VlanScope.name, VlanInventory.status):
        data.setdefault(scope, {}).update({st: n})
    cols = ["Scope", "Total", "Available", "Reserved", "Assigned", "Out of service", "Needs validation", "Utilisation %"]
    rows = []
    for scope, c in sorted(data.items()):
        total = sum(c.values())
        used = c.get("RESERVED", 0) + c.get("ASSIGNED", 0)
        rows.append([scope, total, c.get("AVAILABLE", 0), c.get("RESERVED", 0), c.get("ASSIGNED", 0),
                     c.get("OUT_OF_SERVICE", 0), c.get("NEEDS_VALIDATION", 0), round(100 * used / total, 1) if total else 0])
    return cols, rows


def r_ips(f):
    q = Subnet.query
    if f["site_id"]:
        q = q.filter(Subnet.site_id == f["site_id"])
    subnets = q.order_by(Subnet.network_domain, Subnet.cidr).all()
    u = utilisation(subnets)
    cols = ["Domain", "Subnet", "Name", "Purpose", "Pool", "Size", "Used", "Free", "Utilisation %"]
    rows = [[s.network_domain, s.cidr, s.name, s.purpose, "yes" if s.is_pool else "", u[s.id]["size_label"],
             u[s.id]["used"], u[s.id]["free"] if u[s.id]["free"] is not None else "", u[s.id]["utilisation"]] for s in subnets]
    return cols, rows


def _accesses(f, service_type=None):
    q = ClientAccess.query
    if service_type:
        q = q.join(Service, ClientAccess.service_id == Service.id).filter(Service.service_type == service_type)
    for k in ("site_id", "equipment_id", "client_id"):
        if f[k]:
            q = q.filter(getattr(ClientAccess, k) == f[k])
    if f["status"]:
        q = q.filter(ClientAccess.status == f["status"])
    if f["date_from"]:
        q = q.filter(ClientAccess.activated_at >= f["date_from"])
    if f["date_to"]:
        q = q.filter(ClientAccess.activated_at <= f["date_to"])
    return q.order_by(ClientAccess.id).all()


def r_accesses(f):
    cols = ["Client", "Client ref", "Service", "Service ref", "Site", "Equipment", "Interface", "VLAN", "Scope", "IP",
            "Bandwidth Mbps", "Status", "Activated", "Terminated"]
    rows = []
    for a in _accesses(f):
        rows.append([a.client.name, a.client.reference, a.service.service_type if a.service else "",
                     a.service.reference if a.service else "", a.site.code, a.equipment.name,
                     a.interface.name if a.interface else "", a.vlan.vlan_id if a.vlan else "",
                     a.vlan.scope.name if a.vlan else "",
                     ", ".join(i.address for i in IPAddress.query.filter_by(client_access_id=a.id, status="ASSIGNED")),
                     a.bandwidth_mbps, a.status, _d(a.activated_at), _d(a.terminated_at)])
    return cols, rows


def _services(f, t):
    q = Service.query.filter(Service.service_type == t)
    if f["client_id"]:
        q = q.filter(Service.client_id == f["client_id"])
    if f["status"]:
        q = q.filter(Service.status == f["status"])
    return q.order_by(Service.reference).all()


def r_pri(f):
    cols = ["Service ref", "Client", "Status", "Number range", "Pilot", "Channels", "Signaling", "Switch", "E1 count", "Activated"]
    rows = [[s.reference, s.client.name, s.status, *(getattr(s.pri, k) if s.pri else "" for k in
             ("number_range", "pilot_number", "channels", "signaling", "switch_name", "e1_count")), s.activation_date]
            for s in _services(f, "PRI")]
    return cols, rows


def r_vpls(f):
    cols = ["Service ref", "Client", "Status", "VPLS name", "VPLS/VC ID", "RD", "RT", "Topology", "MTU", "Bandwidth Mbps"]
    rows = [[s.reference, s.client.name, s.status, *(getattr(s.vpls, k) if s.vpls else "" for k in
             ("vpls_name", "vpls_id", "route_distinguisher", "route_target", "topology", "mtu")), s.bandwidth_mbps]
            for s in _services(f, "VPLS")]
    return cols, rows


def _reservations(f, statuses=None):
    q = Reservation.query
    if statuses:
        q = q.filter(Reservation.status.in_(statuses))
    elif f["status"]:
        q = q.filter(Reservation.status == f["status"])
    for k in ("site_id", "equipment_id", "client_id"):
        if f[k]:
            q = q.filter(getattr(Reservation, k) == f[k])
    if f["date_from"]:
        q = q.filter(Reservation.submitted_at >= f["date_from"])
    if f["date_to"]:
        q = q.filter(Reservation.submitted_at <= f["date_to"])
    return q.order_by(Reservation.submitted_at.desc()).all()


RES_COLS = ["Reference", "Kind", "Status", "Client", "Service", "Site", "Equipment", "Interface", "VLAN", "IP",
            "Submitted by", "Role", "Submitted", "Expires", "Reviewer", "Reviewed", "Decision note"]


def _res_row(r):
    return [r.reference, r.kind, r.status, r.client_label, r.service_type, r.site.code if r.site else "",
            r.equipment.name if r.equipment else "", r.interface.name if r.interface else "", r.vlan.vlan_id if r.vlan else "",
            r.ip_address, r.submitted_by.username, r.submitter_role, _d(r.submitted_at), _d(r.expires_at),
            r.reviewer.username if r.reviewer else "", _d(r.reviewed_at), r.decision_note]


def r_reservations(f):
    return RES_COLS, [_res_row(r) for r in _reservations(f)]


def r_pending(f):
    return RES_COLS, [_res_row(r) for r in _reservations(f, ("PENDING_APPROVAL", "CORRECTION_REQUESTED"))]


def r_maintenance(f):
    q = MaintenanceRecord.query
    for k in ("site_id", "equipment_id"):
        if f[k]:
            q = q.filter(getattr(MaintenanceRecord, k) == f[k])
    if f["status"]:
        q = q.filter(MaintenanceRecord.status == f["status"])
    if f["date_from"]:
        q = q.filter(MaintenanceRecord.scheduled_start >= f["date_from"])
    if f["date_to"]:
        q = q.filter(MaintenanceRecord.scheduled_start <= f["date_to"])
    cols = ["Title", "Kind", "Status", "Site", "Equipment", "Technician", "Start", "End", "Completed", "Outcome"]
    rows = [[m.title, m.kind, m.status, m.site.code if m.site else "", m.equipment.name if m.equipment else "",
             m.technician.full_name if m.technician else m.technician_name, _d(m.scheduled_start), _d(m.scheduled_end),
             _d(m.completed_at), m.outcome] for m in q.order_by(MaintenanceRecord.scheduled_start.desc())]
    return cols, rows


TEAM_ENTITIES = ("reservation", "client", "service", "client_access", "incident", "maintenance")


def r_team(f):
    q = AuditLog.query.filter(AuditLog.entity_type.in_(TEAM_ENTITIES))
    if f["date_from"]:
        q = q.filter(AuditLog.created_at >= f["date_from"])
    if f["date_to"]:
        q = q.filter(AuditLog.created_at <= f["date_to"])
    reservations = {r.id: r for r in Reservation.query.filter(Reservation.id.in_(
        q.with_entities(AuditLog.entity_id).filter(AuditLog.entity_type == "reservation")))}
    cols = ["Date", "User", "Action", "Record", "Affected client", "Affected resource", "Submission status", "Reviewer", "Decision"]
    rows = []
    for a in q.order_by(AuditLog.created_at.desc()).limit(5000):
        r = reservations.get(a.entity_id) if a.entity_type == "reservation" else None
        res = " / ".join(str(x) for x in (r.equipment.name if r and r.equipment else None,
                                          r.interface.name if r and r.interface else None,
                                          f"VLAN {r.vlan.vlan_id}" if r and r.vlan else None) if x)
        rows.append([_d(a.created_at), a.username, a.action, a.entity_label, r.client_label if r else "", res,
                     r.status if r else "", r.reviewer.username if r and r.reviewer else "",
                     r.decision_note if r and a.action in ("APPROVE", "REJECT") else ""])
    return cols, rows


REPORTS = {
    "equipment_inventory": ("Equipment inventory by site", r_equipment),
    "equipment_by_category": ("Equipment distribution by category", r_by_category),
    "port_utilisation": ("Port utilisation", r_ports),
    "vlan_utilisation": ("VLAN utilisation", r_vlans),
    "ip_utilisation": ("IP utilisation", r_ips),
    "client_accesses": ("Client access inventory", r_accesses),
    "pri_records": ("PRI records", r_pri),
    "vpls_records": ("VPLS records", r_vpls),
    "reservations": ("Resource reservations", r_reservations),
    "pending_approvals": ("Pending approvals", r_pending),
    "maintenance_history": ("Maintenance history", r_maintenance),
    "team_activity": ("Team activity", r_team),
}


@bp.get("")
@require("reports.view")
def catalogue():
    return jsonify([{"id": k, "title": t} for k, (t, _) in REPORTS.items()])


def _cell(v):
    if v is None:
        return ""
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


@bp.get("/<rid>")
@require("reports.view")
def run(rid):
    if rid not in REPORTS:
        raise ApiError(404, "Unknown report.", "not_found")
    title, fn = REPORTS[rid]
    cols, rows = fn(_args())
    rows = [[_cell(c) for c in r] for r in rows]
    fmt = request.args.get("format", "json")
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(cols)
        w.writerows(rows)
        return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{rid}-{stamp}.csv"'})
    if fmt == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font

        wb = Workbook()
        ws = wb.active
        ws.title = title[:31]
        ws.append(cols)
        for c in ws[1]:
            c.font = Font(bold=True)
        for r in rows:
            ws.append(r)
        for i, col in enumerate(cols, 1):
            width = max([len(str(col))] + [len(str(r[i - 1])) for r in rows[:500]])
            ws.column_dimensions[ws.cell(1, i).column_letter].width = min(max(10, width + 2), 60)
        ws.freeze_panes = "A2"
        out = io.BytesIO()
        wb.save(out)
        return Response(out.getvalue(), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{rid}-{stamp}.xlsx"'})
    return jsonify({"id": rid, "title": title, "columns": cols, "rows": rows[:2000], "total": len(rows)})
