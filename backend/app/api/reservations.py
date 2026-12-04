"""Client access workflow: reservations hold resources atomically, reviewers approve or reject.

Hold rules
  * An exclusive port is held by at most one reservation (interfaces.held_by_reservation_id is UNIQUE).
  * In an EXCLUSIVE VLAN scope a VLAN is held by at most one reservation (vlan_inventory.held_by_reservation_id UNIQUE).
  * A proposed IP is written as a RESERVED ip_addresses row; (network_domain, address) is UNIQUE.
  * Rows are locked with SELECT … FOR UPDATE before checks, so concurrent submissions serialise.
Approval authority
  * USER submissions: Administrator or Manager.  MANAGER submissions: Administrator only.  Never your own.
  * The reservation row is locked when deciding, so the first authorised decision wins.
"""
import ipaddress
import uuid
from datetime import timedelta

from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from .. import audit
from ..auth import require
from ..errors import ApiError, ValidationError
from ..extensions import db
from ..models import (
    OPEN_STATUSES, RESERVATION_STATUSES, SERVICE_TYPES, Client, ClientAccess, Connection, Equipment, Interface, IPAddress,
    Reservation, ReservationEvent, Service, Site, Subnet, VlanAssignment, VlanInventory, VlanScope, utcnow,
)
from ..notify import notify, users_with_roles
from ..permissions import has_permission
from ..validation import F, json_body, paginated, validate
from .ipam import containing_subnet, net
from .vlans import compatible_scopes

bp = Blueprint("reservations", __name__, url_prefix="/api")

NEW_CLIENT_SCHEMA = {
    "name": F("str", required=True, max_len=160),
    "reference": F("str", required=True, max_len=64, upper=True),
    "address": F("str", max_len=255),
    "contact_name": F("str", max_len=128),
    "contact_phone": F("str", max_len=40),
    "contact_email": F("str", max_len=255),
}
REQ_SCHEMA = {
    "client_id": F("fk"),
    "service_type": F("enum", required=True, choices=SERVICE_TYPES),
    "service_id": F("fk"),
    "service_reference": F("str", max_len=64, upper=True),
    "site_id": F("fk", required=True),
    "equipment_id": F("fk", required=True),
    "interface_id": F("fk", required=True),
    "vlan_scope_id": F("fk"),
    "vlan_inventory_id": F("fk"),
    "ip_subnet_id": F("fk"),
    "ip_address": F("ip"),
    "bandwidth_mbps": F("int", min=0, max=10_000_000),
    "description": F("text", max_len=5000),
    "notes": F("text", max_len=5000),
}
CHANGE_SCHEMA = {
    "interface_id": F("fk"),
    "vlan_scope_id": F("fk"),
    "vlan_inventory_id": F("fk"),
    "ip_subnet_id": F("fk"),
    "ip_address": F("ip"),
    "bandwidth_mbps": F("int", min=0, max=10_000_000),
    "description": F("text", max_len=5000),
    "notes": F("text", max_len=5000),
}


# ---------------------------------------------------------------- helpers

def get_res(rid, lock=False) -> Reservation:
    q = Reservation.query.filter_by(id=rid)
    if lock:
        q = q.with_for_update()
    r = q.first()
    if not r:
        raise ApiError(404, "Reservation not found.", "not_found")
    return r


def can_view(r: Reservation) -> bool:
    return g.user.role_code != "USER" or r.submitted_by_id == g.user.id


def can_review(r: Reservation) -> bool:
    if r.submitted_by_id == g.user.id:
        return False
    if r.submitter_role == "USER":
        return has_permission(g.user.role_code, "client_access.approve_user")
    if r.submitter_role == "MANAGER":
        return has_permission(g.user.role_code, "client_access.approve_manager")
    return False


def event(r, action, frm=None, note=None, snapshot=None):
    db.session.add(ReservationEvent(reservation_id=r.id, user_id=g.user.id if g.get("user") else None,
                                    username=g.user.username if g.get("user") else "system", action=action,
                                    from_status=frm, to_status=r.status, note=note, snapshot=snapshot))


def snap(r: Reservation):
    return {"interface": r.interface.name if r.interface else None, "vlan": r.vlan.vlan_id if r.vlan else None,
            "vlan_scope": r.vlan_scope.name if r.vlan_scope else None, "ip_address": r.ip_address,
            "equipment": r.equipment.name if r.equipment else None, "bandwidth_mbps": r.bandwidth_mbps,
            "client": r.client_label, "service_type": r.service_type, "service_reference": r.service_reference}


def link(r):
    return f"/reservations/{r.id}"


def _lock(model, oid):
    return db.session.query(model).filter_by(id=oid).with_for_update().first() if oid else None


def prelock(interface_id=None, vlan_inventory_id=None):
    """Lock the requested port/VLAN rows before writing anything, so competing submissions queue up
    behind each other instead of deadlocking on foreign-key checks."""
    _lock(Interface, interface_id)
    _lock(VlanInventory, vlan_inventory_id)


# ---------------------------------------------------------------- holds

def hold_resources(r: Reservation, keep: ClientAccess | None = None):
    """Validate and hold the reservation's port, VLAN and IP. `keep` = current access (change requests)."""
    errors = {}
    eq = db.session.get(Equipment, r.equipment_id)
    if not eq or (r.site_id and eq.site_id != r.site_id):
        raise ValidationError({"equipment_id": "Select equipment that belongs to the selected site."})

    if r.interface_id and not (keep and keep.interface_id == r.interface_id):
        i = _lock(Interface, r.interface_id)
        cabled = i and Connection.query.filter(Connection.kind == "PHYSICAL", or_(
            Connection.a_interface_id == i.id, Connection.b_interface_id == i.id)).first()
        if not i or i.equipment_id != eq.id:
            errors["interface_id"] = "Select an interface of the selected equipment."
        elif cabled and not i.is_shared:
            errors["interface_id"] = f"{i.name} is an infrastructure link ({cabled.a_equipment.name} ↔ {cabled.b_equipment.name})."
        elif i.is_shared:
            if i.allocation_status not in ("FREE", "RESERVED", "ASSIGNED") or i.admin_status == "DOWN":
                errors["interface_id"] = f"Interface is {i.allocation_status.replace('_', ' ').lower()} and cannot be used."
            elif i.allocation_status == "FREE":
                i.allocation_status = "RESERVED"
        elif i.allocation_status != "FREE" or i.held_by_reservation_id:
            errors["interface_id"] = f"{i.name} is {i.allocation_status.replace('_', ' ').lower()} — choose a FREE port."
        else:
            i.held_by_reservation_id, i.allocation_status = r.id, "RESERVED"

    if r.vlan_inventory_id and not (keep and keep.vlan_inventory_id == r.vlan_inventory_id):
        v = _lock(VlanInventory, r.vlan_inventory_id)
        scope = v.scope if v else None
        if not v or (r.vlan_scope_id and v.scope_id != r.vlan_scope_id):
            errors["vlan_inventory_id"] = "The VLAN is not in the selected scope."
        elif scope.id not in {s.id for s, _ in compatible_scopes(eq)}:
            errors["vlan_scope_id"] = f"Scope {scope.name} does not apply to {eq.name}."
        elif scope.reuse_policy == "EXCLUSIVE":
            if v.status != "AVAILABLE" or v.held_by_reservation_id:
                errors["vlan_inventory_id"] = f"VLAN {v.vlan_id} is {v.status.replace('_', ' ').lower()} in {scope.name}."
            else:
                v.held_by_reservation_id, v.status = r.id, "RESERVED"
        else:
            if v.status not in ("AVAILABLE", "RESERVED", "ASSIGNED"):
                errors["vlan_inventory_id"] = f"VLAN {v.vlan_id} is {v.status.replace('_', ' ').lower()}."
            elif v.status == "AVAILABLE":
                v.status = "RESERVED"
        if v and not errors.get("vlan_inventory_id"):
            r.vlan_scope_id = v.scope_id
    elif r.vlan_scope_id and not r.vlan_inventory_id:
        errors["vlan_inventory_id"] = "Select a VLAN in the chosen scope."

    if r.ip_address:
        sub = db.session.get(Subnet, r.ip_subnet_id) if r.ip_subnet_id else None
        domain = sub.network_domain if sub else "GLOBAL"
        if sub and ipaddress.ip_address(r.ip_address) not in net(sub.cidr):
            errors["ip_address"] = f"{r.ip_address} is not inside {sub.cidr}."
        else:
            sub = sub or containing_subnet(r.ip_address, domain)
            r.ip_subnet_id = sub.id if sub else None
            n = net(sub.cidr) if sub else None
            if n and n.version == 4 and n.prefixlen < 31 and r.ip_address in (str(n.network_address), str(n.broadcast_address)):
                errors["ip_address"] = "Network and broadcast addresses cannot be allocated."
            elif sub and r.ip_address == sub.gateway:
                errors["ip_address"] = "That is the subnet gateway."
            elif IPAddress.query.filter_by(network_domain=domain, address=r.ip_address).first():
                errors["ip_address"] = f"{r.ip_address} is already used in {domain}."
            else:
                db.session.add(IPAddress(address=r.ip_address, network_domain=domain, subnet_id=r.ip_subnet_id,
                                         status="RESERVED", reservation_id=r.id, role="CLIENT",
                                         description=f"Held by {r.reference}"))
    if errors:
        raise ValidationError(errors)
    try:
        db.session.flush()
    except IntegrityError:
        raise ApiError(409, "Another reservation took one of these resources at the same moment. Reload and choose again.", "conflict")


def release_holds(r: Reservation):
    """Return everything this reservation holds. Official assignments are untouched."""
    for i in Interface.query.filter_by(held_by_reservation_id=r.id).with_for_update():
        i.held_by_reservation_id = None
        if i.allocation_status == "RESERVED":
            i.allocation_status = "FREE"
    if r.interface_id:
        i = _lock(Interface, r.interface_id)
        if i and i.is_shared and i.allocation_status == "RESERVED" and not _other_users_of_interface(i, r):
            i.allocation_status = "FREE"
    for v in VlanInventory.query.filter_by(held_by_reservation_id=r.id).with_for_update():
        v.held_by_reservation_id = None
        if v.status == "RESERVED":
            v.status = "AVAILABLE"
    if r.vlan_inventory_id:
        v = _lock(VlanInventory, r.vlan_inventory_id)
        if v and v.scope.reuse_policy == "SHARED" and v.status == "RESERVED" and not _other_users_of_vlan(v, r):
            v.status = "AVAILABLE"
    IPAddress.query.filter_by(reservation_id=r.id, status="RESERVED").delete()


def _other_users_of_interface(i, r):
    if ClientAccess.query.filter(ClientAccess.interface_id == i.id, ClientAccess.status != "TERMINATED").count():
        return True
    return Reservation.query.filter(Reservation.interface_id == i.id, Reservation.id != r.id,
                                    Reservation.status.in_(OPEN_STATUSES)).count() > 0


def _other_users_of_vlan(v, r):
    if VlanAssignment.query.filter_by(vlan_inventory_id=v.id, active=True).count():
        return True
    return Reservation.query.filter(Reservation.vlan_inventory_id == v.id, Reservation.id != r.id,
                                    Reservation.status.in_(OPEN_STATUSES)).count() > 0


def _free_interface_if_unused(iface_id, except_access_id):
    i = _lock(Interface, iface_id)
    if not i:
        return
    still = ClientAccess.query.filter(ClientAccess.interface_id == i.id, ClientAccess.status != "TERMINATED",
                                      ClientAccess.id != except_access_id).count()
    if not still and not i.held_by_reservation_id:
        i.allocation_status = "FREE"


def _free_vlan_if_unused(vlan_id, access_id):
    for a in VlanAssignment.query.filter_by(vlan_inventory_id=vlan_id, client_access_id=access_id, active=True):
        a.active, a.released_at = False, utcnow()
    v = _lock(VlanInventory, vlan_id)
    if v and not VlanAssignment.query.filter_by(vlan_inventory_id=v.id, active=True).count() and not v.held_by_reservation_id:
        v.status = "AVAILABLE"


# ---------------------------------------------------------------- apply approved reservations

def apply(r: Reservation):
    if r.kind == "NEW_ACCESS":
        return _apply_new(r)
    if r.kind == "CHANGE":
        return _apply_change(r)
    return _apply_termination(r)


def _apply_new(r):
    client = r.client
    if not client:
        nc = r.new_client or {}
        if Client.query.filter_by(reference=nc.get("reference")).first():
            raise ApiError(409, f"Client reference {nc.get('reference')} now exists; edit the request to select that client.", "conflict")
        client = Client(**{k: nc.get(k) for k in NEW_CLIENT_SCHEMA}, site_id=r.site_id, created_by_id=r.submitted_by_id)
        db.session.add(client)
        db.session.flush()
        r.client_id = client.id
        audit.record("CREATE", "client", client.id, f"{client.name} ({client.reference})", {"via": r.reference})
    service = r.service
    if not service:
        ref = r.service_reference or f"{r.service_type[:3]}-{r.reference}"
        if Service.query.filter_by(reference=ref).first():
            raise ApiError(409, f"Service reference {ref} is already used.", "conflict")
        service = Service(client_id=client.id, service_type=r.service_type, reference=ref, bandwidth_mbps=r.bandwidth_mbps,
                          status="ACTIVE", activation_date=utcnow().date())
        db.session.add(service)
        db.session.flush()
        r.service_id = service.id
    elif service.status == "PENDING":
        service.status = "ACTIVE"
    acc = ClientAccess(client_id=client.id, service_id=service.id, site_id=r.site_id, equipment_id=r.equipment_id,
                       interface_id=r.interface_id, vlan_inventory_id=r.vlan_inventory_id, bandwidth_mbps=r.bandwidth_mbps,
                       description=r.description, status="ACTIVE", source_reservation_id=r.id)
    db.session.add(acc)
    db.session.flush()
    _commit_resources(r, acc)
    r.client_access_id = acc.id
    audit.record("CREATE", "client_access", acc.id, f"{client.name} @ {acc.equipment.name}", {"reservation": r.reference})
    return acc


def _commit_resources(r, acc):
    if r.interface_id:
        i = _lock(Interface, r.interface_id)
        if i.held_by_reservation_id == r.id:
            i.held_by_reservation_id = None
        i.allocation_status = "ASSIGNED"
    if r.vlan_inventory_id:
        v = _lock(VlanInventory, r.vlan_inventory_id)
        if v.held_by_reservation_id == r.id:
            v.held_by_reservation_id = None
        v.status = "ASSIGNED"
        if not VlanAssignment.query.filter_by(vlan_inventory_id=v.id, client_access_id=acc.id, active=True).first():
            db.session.add(VlanAssignment(vlan_inventory_id=v.id, client_access_id=acc.id, interface_id=acc.interface_id))
    for ip in IPAddress.query.filter_by(reservation_id=r.id):
        ip.status, ip.reservation_id = "ASSIGNED", None
        ip.client_id, ip.client_access_id = acc.client_id, acc.id
        ip.description = f"{acc.client.name} — {r.reference}"


def _apply_change(r):
    acc = db.session.query(ClientAccess).filter_by(id=r.target_access_id).with_for_update().first()
    if not acc or acc.status == "TERMINATED":
        raise ApiError(409, "The client access no longer exists or is terminated.", "conflict")
    before = {"interface_id": acc.interface_id, "vlan_inventory_id": acc.vlan_inventory_id}
    if r.interface_id and r.interface_id != acc.interface_id:
        old = acc.interface_id
        acc.interface_id = r.interface_id
        if old:
            _free_interface_if_unused(old, acc.id)
    if r.vlan_inventory_id and r.vlan_inventory_id != acc.vlan_inventory_id:
        old = acc.vlan_inventory_id
        acc.vlan_inventory_id = r.vlan_inventory_id
        if old:
            _free_vlan_if_unused(old, acc.id)
    if r.ip_address:
        for ip in IPAddress.query.filter_by(client_access_id=acc.id, status="ASSIGNED"):
            ip.status = "DEPRECATED"
    if r.bandwidth_mbps is not None:
        acc.bandwidth_mbps = r.bandwidth_mbps
    if r.description is not None:
        acc.description = r.description
    db.session.flush()
    _commit_resources(r, acc)
    r.client_access_id = acc.id
    audit.record("UPDATE", "client_access", acc.id, f"{acc.client.name} @ {acc.equipment.name}",
                 {"reservation": r.reference, "previous": r.previous_values, "applied": r.proposed_values,
                  "before_ids": before})
    return acc


def _apply_termination(r):
    acc = db.session.query(ClientAccess).filter_by(id=r.target_access_id).with_for_update().first()
    if not acc or acc.status == "TERMINATED":
        raise ApiError(409, "The client access is already terminated.", "conflict")
    acc.status, acc.terminated_at = "TERMINATED", utcnow()
    db.session.flush()
    if acc.interface_id:
        _free_interface_if_unused(acc.interface_id, acc.id)
    if acc.vlan_inventory_id:
        _free_vlan_if_unused(acc.vlan_inventory_id, acc.id)
    for ip in IPAddress.query.filter_by(client_access_id=acc.id, status="ASSIGNED"):
        ip.status = "DEPRECATED"
    if acc.source_reservation_id:
        src = db.session.get(Reservation, acc.source_reservation_id)
        if src and src.status == "ASSIGNED":
            src.status = "RELEASED"
    if acc.service and not ClientAccess.query.filter(ClientAccess.service_id == acc.service_id,
                                                     ClientAccess.status != "TERMINATED").count():
        acc.service.status, acc.service.termination_date = "TERMINATED", utcnow().date()
    r.client_access_id = acc.id
    audit.record("TERMINATE", "client_access", acc.id, f"{acc.client.name} @ {acc.equipment.name}", {"reservation": r.reference})
    return acc


# ---------------------------------------------------------------- expiry

def expire_overdue():
    now = utcnow()
    due = Reservation.query.filter(Reservation.status.in_(OPEN_STATUSES), Reservation.expires_at < now) \
        .with_for_update(skip_locked=True).all()
    for r in due:
        frm = r.status
        release_holds(r)
        r.status = "EXPIRED"
        db.session.add(ReservationEvent(reservation_id=r.id, username="system", action="EXPIRED", from_status=frm,
                                        to_status="EXPIRED", note="Hold period elapsed; resources released."))
        notify([r.submitted_by], "reservation_expired", f"Reservation {r.reference} expired",
               "The hold period elapsed and the resources were released.", link(r))
    db.session.commit()  # always end this transaction so its range locks never meet a later insert
    return len(due)


# ---------------------------------------------------------------- submission

def _expiry(days=None):
    return utcnow() + timedelta(days=days or current_app.config.get("RESERVATION_HOLD_DAYS", 7))


def _new_reference():
    return f"TMP-{uuid.uuid4().hex[:18]}"


def _finalise_reference(r):
    r.reference = f"RSV-{utcnow():%y%m%d}-{r.id:05d}"


def _route_submission(r: Reservation, auto_assign: bool):
    role = g.user.role_code
    if role == "ADMIN":
        if auto_assign:
            apply(r)
            r.status, r.reviewer_id, r.reviewed_at = "ASSIGNED", g.user.id, utcnow()
            r.expires_at = None
        else:
            r.status = "RESERVED"
        return
    r.status = "PENDING_APPROVAL"
    reviewers = users_with_roles("ADMIN") + (users_with_roles("MANAGER") if role == "USER" else [])
    notify(reviewers, "approval_required", f"{r.reference}: {r.kind.replace('_', ' ').lower()} awaiting approval",
           f"{g.user.full_name} submitted {r.client_label or 'a client access'} — {r.service_type}.", link(r),
           exclude_id=g.user.id)


def _client_part(data, v):
    if v.get("client_id"):
        if not db.session.get(Client, v["client_id"]):
            raise ValidationError({"client_id": "Unknown client."})
        return None
    nc = data.get("new_client")
    if not isinstance(nc, dict):
        raise ValidationError({"client_id": "Select an existing client or enter a new one."})
    clean = validate(nc, NEW_CLIENT_SCHEMA)
    if Client.query.filter_by(reference=clean["reference"]).first():
        raise ValidationError({"new_client.reference": "A client with this reference exists — select it instead."})
    return clean


def _check_refs(v):
    if not db.session.get(Site, v["site_id"]):
        raise ValidationError({"site_id": "Unknown site."})
    if v.get("vlan_scope_id") and not db.session.get(VlanScope, v["vlan_scope_id"]):
        raise ValidationError({"vlan_scope_id": "Unknown scope."})
    if v.get("service_id"):
        s = db.session.get(Service, v["service_id"])
        if not s or (v.get("client_id") and s.client_id != v["client_id"]):
            raise ValidationError({"service_id": "The service does not belong to this client."})
        v["service_type"] = s.service_type
    elif v.get("service_reference") and Service.query.filter_by(reference=v["service_reference"]).first():
        raise ValidationError({"service_reference": "This service reference already exists."})
    if v.get("ip_address") and not v.get("ip_subnet_id"):
        pass  # subnet is found automatically
    if v.get("ip_subnet_id") and not db.session.get(Subnet, v["ip_subnet_id"]):
        raise ValidationError({"ip_subnet_id": "Unknown subnet."})


@bp.post("/reservations")
@require("client_access.create")
def submit():
    expire_overdue()
    data = json_body()
    v = validate(data, REQ_SCHEMA)
    new_client = _client_part(data, v)
    _check_refs(v)
    prelock(v.get("interface_id"), v.get("vlan_inventory_id"))
    r = Reservation(reference=_new_reference(), kind="NEW_ACCESS", status="PENDING_APPROVAL", new_client=new_client,
                    submitted_by_id=g.user.id, submitter_role=g.user.role_code, expires_at=_expiry(),
                    **{k: val for k, val in v.items()})
    db.session.add(r)
    db.session.flush()
    _finalise_reference(r)
    hold_resources(r)
    r.proposed_values = snap(r)
    _route_submission(r, auto_assign=data.get("auto_assign", True) is not False)
    event(r, "SUBMITTED", None, v.get("notes"), r.proposed_values)
    audit.record("SUBMIT", "reservation", r.id, f"{r.reference} {r.client_label}", {"status": r.status})
    db.session.commit()
    return jsonify(r.to_dict(history=True)), 201


@bp.post("/client-accesses/<int:aid>/change-requests")
@require("client_access.create")
def submit_change(aid):
    """Change or terminate an existing access. The official record changes only after approval."""
    expire_overdue()
    acc = db.session.get(ClientAccess, aid)
    if not acc or acc.status == "TERMINATED":
        raise ApiError(404, "Active client access not found.", "not_found")
    if Reservation.query.filter(Reservation.target_access_id == acc.id, Reservation.status.in_(OPEN_STATUSES)).count():
        raise ApiError(409, "A change request for this access is already open.", "conflict")
    data = json_body()
    terminate = data.get("terminate") is True
    v = validate(data, CHANGE_SCHEMA)
    prelock(v.get("interface_id"), v.get("vlan_inventory_id"))
    previous = acc.to_dict()
    prev = {"interface": previous["interface"]["name"] if previous["interface"] else None,
            "vlan": previous["vlan"]["vlan_id"] if previous["vlan"] else None,
            "ip_addresses": [i["address"] for i in previous["ip_addresses"]],
            "bandwidth_mbps": acc.bandwidth_mbps, "description": acc.description, "status": acc.status}
    r = Reservation(
        reference=_new_reference(), kind="TERMINATION" if terminate else "CHANGE", status="PENDING_APPROVAL",
        client_id=acc.client_id, service_id=acc.service_id, service_type=acc.service.service_type if acc.service else "OTHER",
        target_access_id=acc.id, site_id=acc.site_id, equipment_id=acc.equipment_id,
        interface_id=(v.get("interface_id") or acc.interface_id) if not terminate else acc.interface_id,
        vlan_scope_id=v.get("vlan_scope_id"),
        vlan_inventory_id=(v.get("vlan_inventory_id") or acc.vlan_inventory_id) if not terminate else acc.vlan_inventory_id,
        ip_subnet_id=v.get("ip_subnet_id") if not terminate else None,
        ip_address=v.get("ip_address") if not terminate else None,
        bandwidth_mbps=v.get("bandwidth_mbps") if "bandwidth_mbps" in data else None,
        description=v.get("description") if "description" in data else None,
        notes=v.get("notes"), previous_values=prev, submitted_by_id=g.user.id, submitter_role=g.user.role_code,
        expires_at=_expiry(),
    )
    if not terminate and not any(k in data for k in CHANGE_SCHEMA if k != "notes"):
        raise ValidationError({"interface_id": "Propose at least one change."})
    db.session.add(r)
    db.session.flush()
    _finalise_reference(r)
    if not terminate:
        hold_resources(r, keep=acc)
    r.proposed_values = {"terminate": True} if terminate else {
        k: val for k, val in {"interface": r.interface.name if r.interface else None,
                              "vlan": r.vlan.vlan_id if r.vlan else None, "ip_address": r.ip_address,
                              "bandwidth_mbps": r.bandwidth_mbps, "description": r.description}.items()
        if val is not None and val != prev.get(k)}
    _route_submission(r, auto_assign=True)
    event(r, "SUBMITTED", None, v.get("notes"), r.proposed_values)
    audit.record("SUBMIT", "reservation", r.id, f"{r.reference} {r.kind} {acc.client.name}", {"status": r.status})
    db.session.commit()
    return jsonify(r.to_dict(history=True)), 201


# ---------------------------------------------------------------- listing

@bp.get("/reservations")
@require("client_access.create")
def list_reservations():
    expire_overdue()
    q = Reservation.query.outerjoin(Client, Reservation.client_id == Client.id)
    if g.user.role_code == "USER" or request.args.get("mine") == "1":
        q = q.filter(Reservation.submitted_by_id == g.user.id)
    if st := request.args.get("status"):
        q = q.filter(Reservation.status.in_(st.split(",")))
    if k := request.args.get("kind"):
        q = q.filter(Reservation.kind == k)
    if s := request.args.get("q", "").strip():
        like = f"%{s}%"
        q = q.filter(or_(Reservation.reference.ilike(like), Client.name.ilike(like), Client.reference.ilike(like),
                         Reservation.service_reference.ilike(like)))
    for key, col in (("site_id", Reservation.site_id), ("equipment_id", Reservation.equipment_id),
                     ("client_id", Reservation.client_id)):
        if val := request.args.get(key, type=int):
            q = q.filter(col == val)
    return jsonify(paginated(q.order_by(Reservation.submitted_at.desc(), Reservation.id.desc()),
                             lambda r: r.to_dict() | {"can_review": can_review(r)}))


@bp.get("/approvals")
@require("client_access.create")
def approval_queue():
    expire_overdue()
    pending = Reservation.query.filter(Reservation.status == "PENDING_APPROVAL").order_by(Reservation.submitted_at).all()
    mine = [r for r in pending if can_review(r)]
    return jsonify({"items": [r.to_dict() | {"can_review": True} for r in mine], "total": len(mine)})


@bp.get("/reservations/<int:rid>")
@require("client_access.create")
def get_one(rid):
    r = get_res(rid)
    if not can_view(r):
        raise ApiError(403, "You can only view your own submissions.", "forbidden")
    return jsonify(r.to_dict(history=True) | {
        "can_review": r.status == "PENDING_APPROVAL" and can_review(r),
        "can_edit": r.submitted_by_id == g.user.id and r.status in ("PENDING_APPROVAL", "CORRECTION_REQUESTED") and r.kind == "NEW_ACCESS",
        "can_cancel": r.status in OPEN_STATUSES and (r.submitted_by_id == g.user.id or g.user.role_code == "ADMIN"),
        "can_activate": r.status == "RESERVED" and g.user.role_code == "ADMIN",
    })


# ---------------------------------------------------------------- edits & decisions

@bp.put("/reservations/<int:rid>")
@require("client_access.create")
def edit(rid):
    r = get_res(rid, lock=True)
    if r.submitted_by_id != g.user.id:
        raise ApiError(403, "Only the submitter can edit a submission.", "forbidden")
    if r.status not in ("PENDING_APPROVAL", "CORRECTION_REQUESTED") or r.kind != "NEW_ACCESS":
        raise ApiError(409, f"A {r.status.replace('_', ' ').lower()} submission cannot be edited.", "conflict")
    data = json_body()
    v = validate(data, REQ_SCHEMA)
    new_client = _client_part(data, v)
    _check_refs(v)
    prelock(v.get("interface_id"), v.get("vlan_inventory_id"))
    frm = r.status
    release_holds(r)
    db.session.flush()
    r.new_client = new_client
    for k in REQ_SCHEMA:
        setattr(r, k, v.get(k))
    hold_resources(r)
    r.proposed_values = snap(r)
    r.status = "PENDING_APPROVAL"
    r.expires_at = _expiry()
    event(r, "RESUBMITTED" if frm == "CORRECTION_REQUESTED" else "EDITED", frm, v.get("notes"), r.proposed_values)
    if frm == "CORRECTION_REQUESTED" and r.reviewer:
        notify([r.reviewer], "approval_required", f"{r.reference} was corrected and resubmitted", None, link(r))
    audit.record("EDIT", "reservation", r.id, r.reference)
    db.session.commit()
    return jsonify(r.to_dict(history=True))


def _decide(rid, need_note=False):
    r = get_res(rid, lock=True)  # row lock: concurrent reviewers wait here, then see the new status
    if r.status != "PENDING_APPROVAL":
        raise ApiError(409, f"Already processed ({r.status.replace('_', ' ').lower()}).", "already_processed")
    if not can_review(r):
        raise ApiError(403, "You are not authorised to review this submission.", "forbidden")
    note = (json_body().get("note") or "").strip() if request.data else ""
    if need_note and not note:
        raise ValidationError({"note": "A reason is required."})
    return r, note[:5000]


@bp.post("/reservations/<int:rid>/approve")
@require("client_access.create")
def approve(rid):
    r, note = _decide(rid)
    apply(r)
    r.status, r.reviewer_id, r.reviewed_at, r.decision_note, r.expires_at = "ASSIGNED", g.user.id, utcnow(), note or None, None
    event(r, "APPROVED", "PENDING_APPROVAL", note)
    notify([r.submitted_by], "approved", f"{r.reference} approved", note or "Resources are now officially assigned.", link(r))
    audit.record("APPROVE", "reservation", r.id, r.reference)
    db.session.commit()
    return jsonify(r.to_dict(history=True))


@bp.post("/reservations/<int:rid>/reject")
@require("client_access.create")
def reject(rid):
    r, note = _decide(rid, need_note=True)
    release_holds(r)
    r.status, r.reviewer_id, r.reviewed_at, r.decision_note, r.expires_at = "REJECTED", g.user.id, utcnow(), note, None
    event(r, "REJECTED", "PENDING_APPROVAL", note)
    notify([r.submitted_by], "rejected", f"{r.reference} rejected", note, link(r))
    audit.record("REJECT", "reservation", r.id, r.reference, {"reason": note})
    db.session.commit()
    return jsonify(r.to_dict(history=True))


@bp.post("/reservations/<int:rid>/request-correction")
@require("client_access.create")
def request_correction(rid):
    r, note = _decide(rid, need_note=True)
    r.status, r.reviewer_id, r.reviewed_at, r.decision_note = "CORRECTION_REQUESTED", g.user.id, utcnow(), note
    event(r, "CORRECTION_REQUESTED", "PENDING_APPROVAL", note)
    notify([r.submitted_by], "correction_requested", f"Correction requested on {r.reference}", note, link(r))
    audit.record("REQUEST_CORRECTION", "reservation", r.id, r.reference, {"note": note})
    db.session.commit()
    return jsonify(r.to_dict(history=True))


@bp.post("/reservations/<int:rid>/cancel")
@require("client_access.create")
def cancel(rid):
    r = get_res(rid, lock=True)
    if r.status not in OPEN_STATUSES:
        raise ApiError(409, "Only open submissions can be cancelled.", "conflict")
    if r.submitted_by_id != g.user.id and g.user.role_code != "ADMIN":
        raise ApiError(403, "Only the submitter or the Administrator can cancel.", "forbidden")
    frm = r.status
    release_holds(r)
    r.status, r.expires_at = "CANCELLED", None
    event(r, "CANCELLED", frm)
    audit.record("CANCEL", "reservation", r.id, r.reference)
    db.session.commit()
    return jsonify(r.to_dict(history=True))


@bp.post("/reservations/<int:rid>/activate")
@require("client_access.direct")
def activate(rid):
    r = get_res(rid, lock=True)
    if r.status != "RESERVED":
        raise ApiError(409, "Only RESERVED holds can be activated.", "conflict")
    apply(r)
    r.status, r.reviewer_id, r.reviewed_at, r.expires_at = "ASSIGNED", g.user.id, utcnow(), None
    event(r, "ACTIVATED", "RESERVED")
    audit.record("ACTIVATE", "reservation", r.id, r.reference)
    db.session.commit()
    return jsonify(r.to_dict(history=True))
