"""IP Address Management: subnets, pools, addresses, utilisation, duplicate/conflict detection."""
import ipaddress

from flask import Blueprint, jsonify, request
from sqlalchemy import or_

from .. import audit
from ..auth import require
from ..errors import ApiError, ValidationError
from ..extensions import db
from ..models import IP_STATUSES, Client, ClientAccess, Equipment, Interface, IPAddress, Site, Subnet
from ..validation import F, json_body, paginated, validate

bp = Blueprint("ipam", __name__, url_prefix="/api")

PURPOSES = ("MANAGEMENT", "CLIENT_POOL", "P2P", "LOOPBACK", "SERVICES", "OTHER")
GRID_LIMIT = 1024  # render per-address map for subnets up to /22 (IPv4)


def net(cidr: str):
    return ipaddress.ip_network(cidr, strict=False)


def usable(n) -> int:
    if n.version == 4 and n.prefixlen < 31:
        return n.num_addresses - 2
    return n.num_addresses


def get_subnet(sid) -> Subnet:
    s = db.session.get(Subnet, sid)
    if not s:
        raise ApiError(404, "Subnet not found.", "not_found")
    return s


def containing_subnet(address: str, domain: str):
    ip = ipaddress.ip_address(address)
    best = None
    for s in Subnet.query.filter_by(network_domain=domain, version=ip.version):
        n = net(s.cidr)
        if ip in n and (best is None or n.prefixlen > net(best.cidr).prefixlen):
            best = s
    return best


def addresses_in(s: Subnet, include_deprecated=False):
    """All recorded addresses inside the subnet's range (including those filed under child subnets)."""
    n = net(s.cidr)
    q = IPAddress.query.filter_by(network_domain=s.network_domain)
    if not include_deprecated:
        q = q.filter(IPAddress.status != "DEPRECATED")
    return [a for a in q if ipaddress.ip_address(a.address) in n]


def utilisation(subnets):
    by_domain = {}
    for d in {s.network_domain for s in subnets}:
        by_domain[d] = [ipaddress.ip_address(a) for (a,) in db.session.query(IPAddress.address)
                        .filter(IPAddress.network_domain == d, IPAddress.status != "DEPRECATED")]
    out = {}
    for s in subnets:
        n = net(s.cidr)
        size = usable(n)
        inside = {str(a) for a in by_domain[s.network_domain] if a.version == n.version and a in n}
        used = len(inside) + (1 if s.gateway and s.gateway not in inside else 0)
        out[s.id] = {"size": size if size < 2 ** 63 else None, "size_label": f"2^{n.max_prefixlen - n.prefixlen}" if size >= 2 ** 63 else str(size),
                     "used": used, "free": max(size - used, 0) if size < 2 ** 63 else None,
                     "utilisation": round(100 * used / size, 1) if size else 0}
    return out


def free_addresses(s: Subnet, count=10):
    n = net(s.cidr)
    used = {a for (a,) in db.session.query(IPAddress.address).filter(IPAddress.network_domain == s.network_domain)}
    if s.gateway:
        used.add(s.gateway)
    out = []
    hosts = n.hosts() if n.version == 4 else (n[i] for i in range(1, min(n.num_addresses, 1 << 20)))
    for h in hosts:
        if str(h) not in used:
            out.append(str(h))
            if len(out) >= count:
                break
    return out


SUBNET_SCHEMA = {
    "cidr": F("str", required=True, max_len=49),
    "network_domain": F("str", max_len=64, upper=True),
    "name": F("str", max_len=128),
    "purpose": F("enum", choices=PURPOSES),
    "is_pool": F("bool"),
    "gateway": F("ip"),
    "site_id": F("fk"),
    "description": F("str", max_len=255),
}


def _clean_subnet(v, current=None):
    if "cidr" in v:
        try:
            n = ipaddress.ip_network(v["cidr"], strict=True)
        except ValueError as e:
            msg = "Host bits are set — use the network address (e.g. 10.0.0.0/24)." if "host bits" in str(e) else "Invalid CIDR."
            raise ValidationError({"cidr": msg})
        v["cidr"], v["version"] = str(n), n.version
    cidr = v.get("cidr", current.cidr if current else None)
    domain = v.get("network_domain") or (current.network_domain if current else "GLOBAL")
    v["network_domain"] = domain
    n = net(cidr)
    if v.get("gateway"):
        if ipaddress.ip_address(v["gateway"]) not in n:
            raise ValidationError({"gateway": "Gateway must be inside the subnet."})
    if v.get("site_id") and not db.session.get(Site, v["site_id"]):
        raise ValidationError({"site_id": "Unknown site."})
    # overlapping networks in one domain are only allowed when nested
    parent = None
    for other in Subnet.query.filter_by(network_domain=domain, version=n.version):
        if current and other.id == current.id:
            continue
        o = net(other.cidr)
        if o == n:
            raise ValidationError({"cidr": f"{cidr} already exists in domain {domain}."})
        if n.overlaps(o):
            if n.subnet_of(o):
                if parent is None or o.prefixlen > net(parent.cidr).prefixlen:
                    parent = other
            elif not o.subnet_of(n):
                raise ValidationError({"cidr": f"Partially overlaps {other.cidr}."})
    v["parent_id"] = parent.id if parent else None
    return v


@bp.get("/subnets")
@require("infra.view")
def list_subnets():
    q = Subnet.query
    if s := request.args.get("q", "").strip():
        like = f"%{s}%"
        q = q.filter(or_(Subnet.cidr.ilike(like), Subnet.name.ilike(like), Subnet.description.ilike(like)))
    if d := request.args.get("network_domain"):
        q = q.filter(Subnet.network_domain == d)
    if sid := request.args.get("site_id", type=int):
        q = q.filter(Subnet.site_id == sid)
    if request.args.get("pool") == "1":
        q = q.filter(Subnet.is_pool.is_(True))
    if v := request.args.get("version", type=int):
        q = q.filter(Subnet.version == v)
    res = paginated(q.order_by(Subnet.network_domain, Subnet.version, Subnet.cidr), lambda x: x)
    u = utilisation(res["items"])
    res["items"] = [s.to_dict(u[s.id]) for s in res["items"]]
    return jsonify(res)


@bp.get("/subnets/domains")
@require("infra.view")
def domains():
    rows = db.session.query(Subnet.network_domain).distinct().order_by(Subnet.network_domain).all()
    return jsonify([r[0] for r in rows])


@bp.get("/subnets/<int:sid>")
@require("infra.view")
def get_one(sid):
    s = get_subnet(sid)
    n = net(s.cidr)
    addrs = addresses_in(s, include_deprecated=True)
    addrs.sort(key=lambda a: ipaddress.ip_address(a.address))
    grid = None
    if n.version == 4 and n.num_addresses <= GRID_LIMIT:
        by_addr = {a.address: a for a in addrs}
        grid = []
        for i, ip in enumerate(n):
            k = str(ip)
            if n.prefixlen < 31 and i == 0:
                state = "NETWORK"
            elif n.prefixlen < 31 and i == n.num_addresses - 1:
                state = "BROADCAST"
            elif k == s.gateway:
                state = "GATEWAY"
            elif k in by_addr and by_addr[k].status != "DEPRECATED":
                state = by_addr[k].status
            else:
                state = "FREE"
            grid.append({"address": k, "state": state, "id": by_addr[k].id if k in by_addr else None})
    children = Subnet.query.filter_by(parent_id=s.id).order_by(Subnet.cidr).all()
    return jsonify(s.to_dict(utilisation([s])[s.id]) | {
        "addresses": [a.to_dict() for a in addrs],
        "grid": grid,
        "children": [c.to_dict() for c in children],
        "next_free": free_addresses(s, 5),
    })


@bp.get("/subnets/<int:sid>/free")
@require("infra.view")
def next_free(sid):
    return jsonify(free_addresses(get_subnet(sid), min(request.args.get("count", 10, type=int), 256)))


@bp.post("/subnets")
@require("network.manage")
def create_subnet():
    v = _clean_subnet(validate(json_body(), SUBNET_SCHEMA))
    s = Subnet(**{k: val for k, val in v.items() if val is not None})
    db.session.add(s)
    db.session.flush()
    # adopt existing child subnets and loose addresses
    n = net(s.cidr)
    for other in Subnet.query.filter(Subnet.network_domain == s.network_domain, Subnet.id != s.id, Subnet.version == s.version):
        if net(other.cidr).subnet_of(n):
            cur = db.session.get(Subnet, other.parent_id) if other.parent_id else None
            if cur is None or net(cur.cidr).prefixlen < n.prefixlen:
                other.parent_id = s.id
    for a in IPAddress.query.filter_by(network_domain=s.network_domain):
        if ipaddress.ip_address(a.address) in n:
            cur = a.subnet
            if cur is None or net(cur.cidr).prefixlen < n.prefixlen:
                a.subnet_id = s.id
    audit.record("CREATE", "subnet", s.id, f"{s.network_domain} {s.cidr}", v)
    db.session.commit()
    return jsonify(s.to_dict()), 201


@bp.put("/subnets/<int:sid>")
@require("network.manage")
def update_subnet(sid):
    s = get_subnet(sid)
    v = validate(json_body(), {k: f for k, f in SUBNET_SCHEMA.items() if k not in ("cidr", "network_domain")}, partial=True)
    v = _clean_subnet(v, s)
    v.pop("version", None)
    before = audit.snapshot(s, list(SUBNET_SCHEMA))
    for k, val in v.items():
        if k == "is_pool" and val is None:
            continue
        setattr(s, k, val)
    audit.record("UPDATE", "subnet", s.id, s.cidr, audit.diff(before, audit.snapshot(s, list(SUBNET_SCHEMA))))
    db.session.commit()
    return jsonify(s.to_dict())


@bp.delete("/subnets/<int:sid>")
@require("network.manage")
def delete_subnet(sid):
    s = get_subnet(sid)
    if s.addresses.count():
        raise ApiError(409, "Cannot delete: IP addresses are recorded in this subnet.", "in_use")
    Subnet.query.filter_by(parent_id=s.id).update({"parent_id": s.parent_id})
    audit.record("DELETE", "subnet", s.id, s.cidr)
    db.session.delete(s)
    db.session.commit()
    return "", 204


# ---------------------------------------------------------------- addresses

IP_SCHEMA = {
    "address": F("ip", required=True),
    "network_domain": F("str", max_len=64, upper=True),
    "status": F("enum", choices=IP_STATUSES),
    "equipment_id": F("fk"),
    "interface_id": F("fk"),
    "client_id": F("fk"),
    "connection_id": F("fk"),
    "role": F("str", max_len=30, upper=True),
    "dns_name": F("str", max_len=255),
    "description": F("str", max_len=255),
}
IP_FIELDS = list(IP_SCHEMA)


def _check_ip(v, current=None):
    domain = v.get("network_domain") or (current.network_domain if current else "GLOBAL")
    v["network_domain"] = domain
    addr = v.get("address") or current.address
    q = IPAddress.query.filter_by(network_domain=domain, address=addr)
    if current:
        q = q.filter(IPAddress.id != current.id)
    if dup := q.first():
        owner = dup.equipment.name if dup.equipment else dup.client.name if dup.client else dup.description or "another record"
        raise ValidationError({"address": f"Duplicate: {addr} is already recorded in {domain} ({owner})."})
    sub = containing_subnet(addr, domain)
    v["subnet_id"] = sub.id if sub else None
    errors = {}
    if v.get("equipment_id") and not db.session.get(Equipment, v["equipment_id"]):
        errors["equipment_id"] = "Unknown equipment."
    if v.get("interface_id"):
        i = db.session.get(Interface, v["interface_id"])
        if not i:
            errors["interface_id"] = "Unknown interface."
        else:
            v["equipment_id"] = v.get("equipment_id") or i.equipment_id
            if i.equipment_id != v["equipment_id"]:
                errors["interface_id"] = "Interface does not belong to the selected equipment."
    if v.get("client_id") and not db.session.get(Client, v["client_id"]):
        errors["client_id"] = "Unknown client."
    if errors:
        raise ValidationError(errors)
    return v, sub


@bp.get("/ip-addresses")
@require("infra.view")
def list_ips():
    q = IPAddress.query
    if s := request.args.get("q", "").strip():
        like = f"%{s}%"
        q = q.outerjoin(Equipment, IPAddress.equipment_id == Equipment.id).filter(
            or_(IPAddress.address.ilike(like), IPAddress.dns_name.ilike(like), IPAddress.description.ilike(like),
                Equipment.name.ilike(like)))
    for key, col in (("subnet_id", IPAddress.subnet_id), ("equipment_id", IPAddress.equipment_id),
                     ("client_id", IPAddress.client_id), ("interface_id", IPAddress.interface_id)):
        if v := request.args.get(key, type=int):
            q = q.filter(col == v)
    if st := request.args.get("status"):
        q = q.filter(IPAddress.status == st)
    return jsonify(paginated(q.order_by(IPAddress.network_domain, IPAddress.address), lambda a: a.to_dict()))


@bp.post("/ip-addresses")
@require("network.manage")
def create_ip():
    v = validate(json_body(), IP_SCHEMA)
    v, sub = _check_ip(v)
    a = IPAddress(**{k: val for k, val in v.items() if val is not None})
    db.session.add(a)
    db.session.flush()
    audit.record("CREATE", "ip_address", a.id, f"{a.network_domain} {a.address}", audit.snapshot(a, IP_FIELDS))
    db.session.commit()
    out = a.to_dict()
    if not sub:
        out["warning"] = "No subnet in this domain contains the address."
    return jsonify(out), 201


def _get_ip(iid):
    a = db.session.get(IPAddress, iid)
    if not a:
        raise ApiError(404, "IP address not found.", "not_found")
    return a


@bp.put("/ip-addresses/<int:iid>")
@require("network.manage")
def update_ip(iid):
    a = _get_ip(iid)
    if a.reservation_id or a.client_access_id:
        raise ApiError(409, "This address is managed by a client reservation/access; change it through the workflow.", "in_use")
    v = validate(json_body(), IP_SCHEMA, partial=True)
    v, _ = _check_ip(v, a)
    before = audit.snapshot(a, IP_FIELDS)
    for k, val in v.items():
        if k == "status" and val is None:
            continue
        setattr(a, k, val)
    audit.record("UPDATE", "ip_address", a.id, f"{a.network_domain} {a.address}", audit.diff(before, audit.snapshot(a, IP_FIELDS)))
    db.session.commit()
    return jsonify(a.to_dict())


@bp.delete("/ip-addresses/<int:iid>")
@require("network.manage")
def delete_ip(iid):
    a = _get_ip(iid)
    if a.reservation_id or (a.client_access_id and ClientAccess.query.filter_by(id=a.client_access_id, status="ACTIVE").count()):
        raise ApiError(409, "This address belongs to an active reservation or client access.", "in_use")
    audit.record("DELETE", "ip_address", a.id, f"{a.network_domain} {a.address}", audit.snapshot(a, IP_FIELDS))
    db.session.delete(a)
    db.session.commit()
    return "", 204


@bp.get("/ipam/conflicts")
@require("infra.view")
def conflicts():
    """Data-quality findings; nothing is changed automatically."""
    out = []
    for a in IPAddress.query.filter(IPAddress.subnet_id.is_(None)):
        out.append({"kind": "NO_SUBNET", "address": a.address, "domain": a.network_domain, "ip_id": a.id,
                    "message": "Recorded address is not inside any registered subnet."})
    mgmt = Equipment.query.filter(Equipment.management_ip.isnot(None)).all()
    recorded = {a.address: a for a in IPAddress.query.filter_by(network_domain="GLOBAL")}
    for e in mgmt:
        a = recorded.get(e.management_ip)
        if a and a.equipment_id and a.equipment_id != e.id:
            out.append({"kind": "MGMT_IP_CONFLICT", "address": e.management_ip, "domain": "GLOBAL", "ip_id": a.id,
                        "equipment_id": e.id,
                        "message": f"Management IP of {e.name} is recorded in IPAM for {a.equipment.name}."})
    return jsonify(out)
