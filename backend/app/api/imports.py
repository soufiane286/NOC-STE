"""Legacy Data Transition: Excel / CSV / Grist CSV → staging → mapping → validation → controlled commit.

Principles: nothing is published without the Administrator's commit; original values are kept untouched in
staging (raw) with file/sheet/row references; corrections are stored separately (overrides); imported ports and
VLANs default to NEEDS_VALIDATION; missing information is never invented.
"""
import csv
import io
import ipaddress
import re
from dataclasses import dataclass, field

from flask import Blueprint, Response, g, jsonify, request
from sqlalchemy import func

from .. import audit
from ..auth import require
from ..errors import ApiError, ValidationError
from ..extensions import db
from ..models import (
    INTERFACE_TYPES, SERVICE_STATUSES, SERVICE_TYPES, SITE_CATEGORIES, Client, Equipment, EquipmentType,
    ImportBatch, ImportError_, ImportFieldMapping, ImportStagingRecord, Interface, IPAddress, Manufacturer,
    PriRecord, Service, Site, Subnet, VlanInventory, VlanScope, VplsRecord, utcnow,
)
from ..validation import MAC_RE, paginated
from .ipam import containing_subnet

bp = Blueprint("imports", __name__, url_prefix="/api/imports")
MAX_ROWS = 20000


@dataclass
class Fd:
    key: str
    label: str
    required: bool = False
    aliases: tuple = ()
    hint: str = ""


def norm(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


# ---------------------------------------------------------------- entity specifications

SPECS: dict[str, dict] = {
    "sites": {"title": "Sites", "fields": [
        Fd("code", "Site code", True, ("sitecode", "codesite", "siteid")), Fd("name", "Site name", True, ("site", "sitename", "nom", "nomsite")),
        Fd("city", "City", aliases=("ville",)), Fd("region", "Region", aliases=("zone", "area")), Fd("address", "Address", aliases=("adresse",)),
        Fd("latitude", "Latitude", aliases=("lat",)), Fd("longitude", "Longitude", aliases=("lon", "lng", "long")),
        Fd("category", "Category", aliases=("type", "sitetype"), hint=", ".join(SITE_CATEGORIES)), Fd("description", "Description")]},
    "equipment": {"title": "Equipment", "fields": [
        Fd("name", "Equipment name", True, ("equipment", "equipement", "device", "nom")), Fd("site", "Site (code or name)", True, ("sitecode", "site")),
        Fd("category", "Category (code or name)", True, ("type", "equipmenttype", "categorie")), Fd("hostname", "Hostname", aliases=("host",)),
        Fd("manufacturer", "Manufacturer", aliases=("vendor", "constructeur", "brand")), Fd("model", "Model", aliases=("modele",)),
        Fd("serial_number", "Serial number", aliases=("serial", "sn", "numeroserie")), Fd("asset_ref", "Asset reference", aliases=("asset", "assettag")),
        Fd("management_ip", "Management IP", aliases=("ip", "ipmgmt", "mgmtip", "adresseip")), Fd("mac_address", "MAC address", aliases=("mac",)),
        Fd("hardware_version", "Hardware version", aliases=("hw",)), Fd("software_version", "Software version", aliases=("sw", "os", "version")),
        Fd("description", "Description")]},
    "interfaces": {"title": "Interfaces & ports", "fields": [
        Fd("equipment", "Equipment (name or hostname)", True, ("device", "equipement", "node")), Fd("name", "Interface name", True, ("interface", "port", "ifname")),
        Fd("if_type", "Interface type", aliases=("type",), hint=", ".join(INTERFACE_TYPES)), Fd("speed_mbps", "Speed (Mbps)", aliases=("speed", "debit")),
        Fd("allocation_status", "Allocation status", aliases=("status", "etat"), hint="Only OUT_OF_SERVICE is honoured; everything else is staged as NEEDS_VALIDATION"),
        Fd("description", "Description", aliases=("client", "comment"))]},
    "subnets": {"title": "Subnets", "fields": [
        Fd("cidr", "CIDR", True, ("subnet", "network", "reseau", "prefix")), Fd("network_domain", "Network domain / VRF", aliases=("vrf", "domain")),
        Fd("name", "Name"), Fd("purpose", "Purpose"), Fd("gateway", "Gateway", aliases=("gw",)), Fd("site", "Site (code or name)"), Fd("description", "Description")]},
    "ip_addresses": {"title": "IP addresses", "fields": [
        Fd("address", "IP address", True, ("ip", "adresseip", "ipaddress")), Fd("network_domain", "Network domain / VRF", aliases=("vrf", "domain")),
        Fd("equipment", "Equipment (name or hostname)", aliases=("device",)), Fd("interface", "Interface"), Fd("dns_name", "DNS name", aliases=("dns", "fqdn")),
        Fd("description", "Description", aliases=("client", "comment"))]},
    "vlans": {"title": "VLAN inventory", "fields": [
        Fd("scope", "VLAN scope (name)", True, ("domain", "scopename")), Fd("vlan_id", "VLAN ID", True, ("vlan", "vlanid", "id")),
        Fd("name", "VLAN name"), Fd("description", "Description", aliases=("client", "comment")),
        Fd("status", "Status", hint="Only OUT_OF_SERVICE is honoured; everything else is staged as NEEDS_VALIDATION")]},
    "clients": {"title": "Clients", "fields": [
        Fd("reference", "Client reference", True, ("ref", "clientref", "code", "nd")), Fd("name", "Client name", True, ("client", "nom", "raisonsociale")),
        Fd("address", "Address", aliases=("adresse",)), Fd("contact_name", "Contact name", aliases=("contact",)),
        Fd("contact_phone", "Contact phone", aliases=("phone", "tel", "telephone")), Fd("contact_email", "Contact e-mail", aliases=("email", "mail")),
        Fd("site", "Site (code or name)"), Fd("technical_description", "Technical description", aliases=("technical", "notes"))]},
    "services": {"title": "Services (PRI / VPLS / other)", "fields": [
        Fd("client_reference", "Client reference", True, ("clientref", "client")), Fd("service_type", "Service type", True, ("type",), ", ".join(SERVICE_TYPES)),
        Fd("reference", "Service / ND reference", True, ("nd", "ndref", "serviceref", "ref")), Fd("name", "Service name"),
        Fd("bandwidth_mbps", "Bandwidth (Mbps)", aliases=("bandwidth", "debit")), Fd("status", "Status", hint=", ".join(SERVICE_STATUSES)),
        Fd("number_range", "PRI number range", aliases=("numbers", "range", "sda")), Fd("pilot_number", "PRI pilot number", aliases=("pilot",)),
        Fd("channels", "PRI channels"), Fd("signaling", "PRI signaling"),
        Fd("vpls_name", "VPLS name"), Fd("vpls_id", "VPLS / VC ID", aliases=("vcid", "vsi")), Fd("description", "Description")]},
}

IF_TYPE_ALIASES = {"GE": "GIGABIT_ETHERNET", "GI": "GIGABIT_ETHERNET", "GIGABITETHERNET": "GIGABIT_ETHERNET", "FE": "FAST_ETHERNET",
                   "FASTETHERNET": "FAST_ETHERNET", "TE": "TEN_GIGABIT_ETHERNET", "XE": "TEN_GIGABIT_ETHERNET", "10GE": "TEN_GIGABIT_ETHERNET",
                   "SFP+": "SFP_PLUS", "OPTIQUE": "FIBER", "FIBRE": "FIBER", "ETH": "ETHERNET"}


def _site(ref):
    if not ref:
        return None, None
    s = Site.query.filter(func.upper(Site.code) == ref.upper()).first()
    if s:
        return s, None
    m = Site.query.filter(func.lower(Site.name) == ref.lower()).all()
    if len(m) == 1:
        return m[0], None
    return None, ("Ambiguous site name" if m else f"Unknown site '{ref}'")


def _equipment(ref):
    m = Equipment.query.filter((func.lower(Equipment.name) == ref.lower()) | (func.lower(Equipment.hostname) == ref.lower())).all()
    if len(m) == 1:
        return m[0], None
    if m:
        return None, f"'{ref}' matches {len(m)} devices — ambiguous"
    loose = [e for e in Equipment.query.all() if norm(e.name) == norm(ref) or (e.hostname and norm(e.hostname) == norm(ref))]
    if len(loose) == 1:
        return loose[0], f"Matched '{ref}' to '{loose[0].name}' ignoring spacing/punctuation — check the name"
    return None, f"Unknown equipment '{ref}'"


def _num(v):
    if v in (None, ""):
        return None
    s = str(v).strip().replace(",", ".")
    try:
        f = float(s)
    except ValueError:
        return "ERR"
    return int(f) if f.is_integer() else f


class Check:
    def __init__(self):
        self.items = []

    def err(self, f, code, msg):
        self.items.append(("ERROR", f, code, msg))

    def warn(self, f, code, msg):
        self.items.append(("WARNING", f, code, msg))

    def dup(self, f, msg):
        self.items.append(("DUPLICATE", f, "duplicate", msg))


def validate_record(entity, m: dict, c: Check, seen: dict):
    """Returns resolved values for commit. Never alters the meaning of source data."""
    spec = SPECS[entity]
    for f in spec["fields"]:
        if f.required and not m.get(f.key):
            c.err(f.key, "missing", f"{f.label} is missing.")
    out = dict(m)

    def once(key, label):
        k = (entity, key)
        if k in seen and seen[k] != m.get("_row"):
            c.dup(None, f"{label} appears more than once in this file (row {seen[k]}).")
        else:
            seen.setdefault(k, m.get("_row"))

    if entity == "sites":
        if m.get("code"):
            out["code"] = m["code"].upper()
            once(out["code"], f"Site code {out['code']}")
            if Site.query.filter(func.upper(Site.code) == out["code"]).first():
                c.dup("code", f"Site {out['code']} already exists.")
        lat, lng = _num(m.get("latitude")), _num(m.get("longitude"))
        if lat == "ERR" or (lat is not None and not -90 <= lat <= 90):
            c.err("latitude", "invalid", "Invalid latitude.")
        if lng == "ERR" or (lng is not None and not -180 <= lng <= 180):
            c.err("longitude", "invalid", "Invalid longitude.")
        if (lat is None) != (lng is None):
            c.warn("latitude", "partial_coords", "Only one coordinate given — both will be left empty.")
            lat = lng = None
        out["latitude"], out["longitude"] = (lat, lng) if lat != "ERR" and lng != "ERR" else (None, None)
        cat = (m.get("category") or "").upper().replace(" ", "_")
        if cat and cat not in SITE_CATEGORIES:
            c.warn("category", "unknown_category", f"Unknown category '{m['category']}' — will be stored as OTHER.")
            cat = "OTHER"
        out["category"] = cat or "OTHER"

    elif entity == "equipment":
        site, e = _site(m.get("site"))
        if m.get("site") and not site:
            c.err("site", "missing_reference", e)
        out["site_id"] = site.id if site else None
        cat = m.get("category") or ""
        t = EquipmentType.query.filter((func.upper(EquipmentType.code) == cat.upper()) | (func.lower(EquipmentType.name) == cat.lower())).first() if cat else None
        if cat and not t:
            c.err("category", "missing_reference", f"Unknown category '{cat}'. Create it in Settings or correct the value.")
        out["equipment_type_id"] = t.id if t else None
        if m.get("name"):
            once(norm(m["name"]), f"Equipment {m['name']}")
            exact = Equipment.query.filter(func.lower(Equipment.name) == m["name"].lower()).first()
            if exact:
                c.dup("name", f"Equipment '{exact.name}' already exists.")
            elif any(norm(x.name) == norm(m["name"]) for x in Equipment.query.with_entities(Equipment.name)):
                c.warn("name", "inconsistent_name", "A device with a similar name (different spacing/case) exists.")
        for k, col in (("hostname", Equipment.hostname), ("serial_number", Equipment.serial_number), ("asset_ref", Equipment.asset_ref)):
            if m.get(k):
                once(f"{k}:{m[k].lower()}", f"{k} {m[k]}")
                if Equipment.query.filter(col == m[k]).first():
                    c.dup(k, f"{k.replace('_', ' ').title()} {m[k]} is already used.")
        if m.get("management_ip"):
            try:
                out["management_ip"] = str(ipaddress.ip_address(m["management_ip"].strip()))
                if Equipment.query.filter_by(management_ip=out["management_ip"]).first():
                    c.err("management_ip", "duplicate_ip", f"Management IP {out['management_ip']} is already used.")
            except ValueError:
                c.err("management_ip", "invalid_ip", f"Invalid IP address '{m['management_ip']}'.")
        if m.get("mac_address") and not MAC_RE.match(m["mac_address"].strip()):
            c.err("mac_address", "invalid_mac", "Invalid MAC address.")
        if m.get("manufacturer"):
            mf = Manufacturer.query.filter(func.lower(Manufacturer.name) == m["manufacturer"].lower()).first()
            if not mf:
                c.warn("manufacturer", "new_manufacturer", f"Manufacturer '{m['manufacturer']}' will be added to the list.")

    elif entity == "interfaces":
        eq, e = _equipment(m["equipment"]) if m.get("equipment") else (None, None)
        if m.get("equipment") and not eq:
            c.err("equipment", "ambiguous" if "ambiguous" in (e or "") else "missing_reference", e)
        elif e:
            c.warn("equipment", "inconsistent_name", e)
        out["equipment_id"] = eq.id if eq else None
        if eq and m.get("name"):
            once(f"{eq.id}:{m['name'].lower()}", f"Interface {eq.name} {m['name']}")
            if Interface.query.filter_by(equipment_id=eq.id, name=m["name"]).first():
                c.dup("name", f"{eq.name} already has {m['name']}.")
        t = (m.get("if_type") or "").upper().replace(" ", "_").replace("-", "_")
        t = IF_TYPE_ALIASES.get(t.replace("_", ""), t)
        if not t and m.get("name"):
            for prefix, guess in (("gi", "GIGABIT_ETHERNET"), ("te", "TEN_GIGABIT_ETHERNET"), ("xe", "TEN_GIGABIT_ETHERNET"),
                                  ("fa", "FAST_ETHERNET"), ("e1", "E1"), ("se", "SERIAL")):
                if m["name"].lower().startswith(prefix):
                    t = guess
                    c.warn("if_type", "inferred_type", f"Type not given; inferred {guess} from the name.")
                    break
        if t and t not in INTERFACE_TYPES:
            c.warn("if_type", "unknown_type", f"Unknown type '{m.get('if_type')}' — stored as OTHER.")
            t = "OTHER"
        out["if_type"] = t or "OTHER"
        sp = _num(m.get("speed_mbps"))
        if sp == "ERR":
            c.err("speed_mbps", "invalid", "Speed must be a number (Mbps).")
        out["speed_mbps"] = sp if sp != "ERR" else None
        st = (m.get("allocation_status") or "").upper().replace(" ", "_")
        out["allocation_status"] = "OUT_OF_SERVICE" if st == "OUT_OF_SERVICE" else "NEEDS_VALIDATION"
        if st in ("FREE", "LIBRE", "AVAILABLE") or not st:
            c.warn("allocation_status", "needs_validation", "Port availability is unverified — staged as NEEDS_VALIDATION.")

    elif entity == "subnets":
        try:
            n = ipaddress.ip_network(m.get("cidr", "").strip(), strict=True)
            out["cidr"], out["version"] = str(n), n.version
            dom = (m.get("network_domain") or "GLOBAL").upper()
            out["network_domain"] = dom
            once(f"{dom}:{n}", f"Subnet {n}")
            if Subnet.query.filter_by(network_domain=dom, cidr=str(n)).first():
                c.dup("cidr", f"{n} already exists in {dom}.")
            if m.get("gateway"):
                try:
                    if ipaddress.ip_address(m["gateway"].strip()) not in n:
                        c.err("gateway", "invalid", "Gateway is outside the subnet.")
                except ValueError:
                    c.err("gateway", "invalid_ip", "Invalid gateway address.")
        except ValueError as ex:
            if m.get("cidr"):
                c.err("cidr", "invalid", "Host bits set — not a network address." if "host bits" in str(ex) else f"Invalid CIDR '{m.get('cidr')}'.")
        site, e = _site(m.get("site"))
        if m.get("site") and not site:
            c.err("site", "missing_reference", e)
        out["site_id"] = site.id if site else None

    elif entity == "ip_addresses":
        try:
            out["address"] = str(ipaddress.ip_address((m.get("address") or "").strip().split("/")[0]))
            dom = (m.get("network_domain") or "GLOBAL").upper()
            out["network_domain"] = dom
            once(f"{dom}:{out['address']}", f"IP {out['address']}")
            if IPAddress.query.filter_by(network_domain=dom, address=out["address"]).first():
                c.dup("address", f"{out['address']} is already recorded in {dom}.")
            if not containing_subnet(out["address"], dom):
                c.warn("address", "no_subnet", "No registered subnet contains this address (import subnets first).")
        except ValueError:
            if m.get("address"):
                c.err("address", "invalid_ip", f"Invalid IP address '{m.get('address')}'.")
        eq = None
        if m.get("equipment"):
            eq, e = _equipment(m["equipment"])
            if not eq:
                c.err("equipment", "missing_reference", e)
            elif e:
                c.warn("equipment", "inconsistent_name", e)
        out["equipment_id"] = eq.id if eq else None
        out["interface_id"] = None
        if m.get("interface"):
            if not eq:
                c.err("interface", "ambiguous", "Interface given without a resolvable equipment.")
            else:
                i = Interface.query.filter(Interface.equipment_id == eq.id, func.lower(Interface.name) == m["interface"].lower()).first()
                if not i:
                    c.err("interface", "missing_reference", f"{eq.name} has no interface '{m['interface']}'.")
                out["interface_id"] = i.id if i else None

    elif entity == "vlans":
        scope = VlanScope.query.filter(func.lower(VlanScope.name) == (m.get("scope") or "").lower()).first() if m.get("scope") else None
        if m.get("scope") and not scope:
            c.err("scope", "missing_reference", f"Unknown VLAN scope '{m['scope']}'. Create the scope first.")
        out["scope_id"] = scope.id if scope else None
        vid = _num(m.get("vlan_id"))
        if m.get("vlan_id") and (vid == "ERR" or not isinstance(vid, int) or not 1 <= vid <= 4094):
            c.err("vlan_id", "invalid", "VLAN ID must be 1–4094.")
            vid = None
        out["vlan_id"] = vid
        if scope and vid:
            k = (entity, f"{scope.id}:{vid}")
            if k in seen and seen[k] != m.get("_row"):
                c.err("vlan_id", "vlan_conflict", f"VLAN {vid} is listed twice for scope {scope.name} (row {seen[k]}).")
            seen.setdefault(k, m.get("_row"))
            if VlanInventory.query.filter_by(scope_id=scope.id, vlan_id=vid).first():
                c.dup("vlan_id", f"VLAN {vid} already exists in {scope.name}.")
        st = (m.get("status") or "").upper().replace(" ", "_")
        out["status"] = "OUT_OF_SERVICE" if st == "OUT_OF_SERVICE" else "NEEDS_VALIDATION"

    elif entity == "clients":
        if m.get("reference"):
            out["reference"] = m["reference"].upper()
            once(out["reference"], f"Client {out['reference']}")
            if Client.query.filter_by(reference=out["reference"]).first():
                c.dup("reference", f"Client {out['reference']} already exists.")
        site, e = _site(m.get("site"))
        if m.get("site") and not site:
            c.warn("site", "missing_reference", f"{e} — client will be imported without a site.")
        out["site_id"] = site.id if site else None
        if m.get("contact_email") and "@" not in m["contact_email"]:
            c.warn("contact_email", "invalid", "E-mail looks invalid; it will be kept as written.")

    elif entity == "services":
        cl = Client.query.filter_by(reference=(m.get("client_reference") or "").upper()).first() if m.get("client_reference") else None
        if m.get("client_reference") and not cl:
            c.err("client_reference", "missing_reference", f"Unknown client '{m['client_reference']}' — import clients first.")
        out["client_id"] = cl.id if cl else None
        t = (m.get("service_type") or "").upper().replace(" ", "_")
        t = {"ETHERNET": "ETHERNET_ACCESS", "ETH": "ETHERNET_ACCESS"}.get(t, t)
        if m.get("service_type") and t not in SERVICE_TYPES:
            c.err("service_type", "invalid", f"Service type must be one of {', '.join(SERVICE_TYPES)}.")
        out["service_type"] = t
        if m.get("reference"):
            out["reference"] = m["reference"].upper()
            once(out["reference"], f"Service {out['reference']}")
            if Service.query.filter_by(reference=out["reference"]).first():
                c.dup("reference", f"Service {out['reference']} already exists.")
        st = (m.get("status") or "").upper()
        if st and st not in SERVICE_STATUSES:
            c.warn("status", "unknown_status", f"Unknown status '{m['status']}' — stored as PENDING.")
            st = ""
        out["status"] = st or "PENDING"
        for k in ("bandwidth_mbps", "channels"):
            n = _num(m.get(k))
            if n == "ERR":
                c.err(k, "invalid", "Must be a number.")
            out[k] = n if n != "ERR" else None
        if t != "PRI" and any(m.get(k) for k in ("number_range", "pilot_number", "channels", "signaling")):
            c.warn("service_type", "type_mismatch", "PRI fields are filled on a non-PRI service; they will be ignored.")
        if t != "VPLS" and any(m.get(k) for k in ("vpls_name", "vpls_id")):
            c.warn("service_type", "type_mismatch", "VPLS fields are filled on a non-VPLS service; they will be ignored.")
    return out


def commit_record(entity, v: dict):
    pick = lambda *ks: {k: v.get(k) or None for k in ks}  # noqa: E731
    if entity == "sites":
        obj = Site(**pick("code", "name", "city", "region", "address", "description"), latitude=v.get("latitude"),
                   longitude=v.get("longitude"), category=v["category"], status="UNKNOWN", status_source="MANUAL")
    elif entity == "equipment":
        mf = None
        if v.get("manufacturer"):
            mf = Manufacturer.query.filter(func.lower(Manufacturer.name) == v["manufacturer"].lower()).first()
            if not mf:
                mf = Manufacturer(name=v["manufacturer"])
                db.session.add(mf)
                db.session.flush()
        mac = v.get("mac_address")
        if mac:
            h = re.sub(r"[^0-9A-Fa-f]", "", mac).upper()
            mac = ":".join(h[i:i + 2] for i in range(0, 12, 2))
        obj = Equipment(**pick("name", "hostname", "asset_ref", "model", "serial_number", "hardware_version",
                               "software_version", "management_ip", "description"),
                        mac_address=mac, site_id=v["site_id"], equipment_type_id=v["equipment_type_id"],
                        manufacturer_id=mf.id if mf else None, status="UNKNOWN", status_source="MANUAL")
    elif entity == "interfaces":
        obj = Interface(equipment_id=v["equipment_id"], name=v["name"], if_type=v["if_type"], speed_mbps=v.get("speed_mbps"),
                        allocation_status=v["allocation_status"], description=v.get("description") or None)
    elif entity == "subnets":
        obj = Subnet(cidr=v["cidr"], version=v["version"], network_domain=v["network_domain"], name=v.get("name") or None,
                     purpose=(v.get("purpose") or "").upper()[:40] or None, gateway=v.get("gateway") or None,
                     site_id=v.get("site_id"), description=v.get("description") or None)
    elif entity == "ip_addresses":
        sub = containing_subnet(v["address"], v["network_domain"])
        obj = IPAddress(address=v["address"], network_domain=v["network_domain"], subnet_id=sub.id if sub else None,
                        status="NEEDS_VALIDATION", equipment_id=v.get("equipment_id"), interface_id=v.get("interface_id"),
                        dns_name=v.get("dns_name") or None, description=v.get("description") or None)
    elif entity == "vlans":
        obj = VlanInventory(scope_id=v["scope_id"], vlan_id=v["vlan_id"], name=v.get("name") or None,
                            description=v.get("description") or None, status=v["status"])
    elif entity == "clients":
        obj = Client(**pick("reference", "name", "address", "contact_name", "contact_phone", "contact_email",
                            "technical_description"), site_id=v.get("site_id"), created_by_id=g.user.id)
    elif entity == "services":
        obj = Service(client_id=v["client_id"], service_type=v["service_type"], reference=v["reference"],
                      name=v.get("name") or None, bandwidth_mbps=v.get("bandwidth_mbps"), status=v["status"],
                      description=v.get("description") or None)
        if v["service_type"] == "PRI":
            obj.pri = PriRecord(number_range=v.get("number_range") or None, pilot_number=v.get("pilot_number") or None,
                                channels=v.get("channels"), signaling=v.get("signaling") or None)
        if v["service_type"] == "VPLS":
            obj.vpls = VplsRecord(vpls_name=v.get("vpls_name") or None, vpls_id=v.get("vpls_id") or None)
    else:
        raise ApiError(400, "Unknown entity.", "bad_request")
    db.session.add(obj)
    db.session.flush()
    return obj.id


# ---------------------------------------------------------------- parsing

def _cell(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if hasattr(v, "isoformat"):
        return v.isoformat()[:10]
    return str(v).strip()


def parse_upload(f, sheet=None):
    name = f.filename or "upload"
    data = f.read()
    if name.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook

        try:
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception:
            raise ValidationError({"file": "The Excel file could not be read."})
        sheets = wb.sheetnames
        if sheet is None and len(sheets) > 1:
            return {"needs_sheet": True, "sheets": sheets}
        ws = wb[sheet or sheets[0]] if (sheet or sheets[0]) in sheets else None
        if ws is None:
            raise ValidationError({"sheet": "Unknown worksheet."})
        rows = [[_cell(c) for c in r] for r in ws.iter_rows(values_only=True)]
        kind, sheet_name = "XLSX", ws.title
    elif name.lower().endswith((".csv", ".txt", ".tsv")):
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        try:
            dialect = csv.Sniffer().sniff(text[:5000], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), dialect)]
        kind, sheet_name = "CSV", None
    else:
        raise ValidationError({"file": "Upload an .xlsx, .csv or Grist CSV export."})
    # header = first non-empty row; keep original sheet row numbers
    start = next((i for i, r in enumerate(rows) if any(r)), None)
    if start is None:
        raise ValidationError({"file": "The sheet is empty."})
    header, seen = [], {}
    for i, h in enumerate(rows[start]):
        h = h or f"Column {i + 1}"
        seen[h] = seen.get(h, 0) + 1
        header.append(h if seen[h] == 1 else f"{h} ({seen[h]})")
    body = [(start + 2 + i, r) for i, r in enumerate(rows[start + 1:]) if any(r)]
    if len(body) > MAX_ROWS:
        raise ValidationError({"file": f"Too many rows ({len(body)}); split the file (max {MAX_ROWS})."})
    records = [(n, {header[j]: (r[j] if j < len(r) else "") for j in range(len(header))}) for n, r in body]
    return {"kind": kind, "sheet": sheet_name, "columns": header, "records": records, "file": name}


def suggest_mapping(entity, columns):
    out = {}
    cols = {norm(c): c for c in columns}
    for f in SPECS[entity]["fields"]:
        for cand in (f.key, f.label, *f.aliases):
            if norm(cand) in cols and cols[norm(cand)] not in out.values():
                out[f.key] = cols[norm(cand)]
                break
    return out


# ---------------------------------------------------------------- validation runner

def mapping_of(b):
    return {m.target_field: m.source_column for m in ImportFieldMapping.query.filter_by(batch_id=b.id)}


def revalidate(b: ImportBatch, records=None):
    mp = mapping_of(b)
    seen = {}
    all_recs = ImportStagingRecord.query.filter_by(batch_id=b.id).order_by(ImportStagingRecord.row_number).all()
    targets = {r.id for r in records} if records is not None else None
    for r in all_recs:
        if r.status in ("IMPORTED",):
            continue
        m = {k: (r.raw.get(col) or "").strip() for k, col in mp.items() if col}
        m.update({k: str(v).strip() for k, v in (r.overrides or {}).items() if k != "_skip"})
        m["_row"] = r.row_number
        c = Check()
        resolved = validate_record(b.entity_type, m, c, seen)
        if targets is not None and r.id not in targets:
            continue
        ImportError_.query.filter_by(record_id=r.id).delete()
        for sev, f, code, msg in c.items:
            db.session.add(ImportError_(record_id=r.id, batch_id=b.id, severity="ERROR" if sev == "ERROR" else "WARNING",
                                        field=f, code=code, message=msg[:500]))
        resolved.pop("_row", None)
        r.mapped = resolved
        sev = {s for s, *_ in c.items}
        if (r.overrides or {}).get("_skip"):
            r.status = "SKIPPED"
        elif "ERROR" in sev:
            r.status = "ERROR"
        elif "DUPLICATE" in sev:
            r.status = "DUPLICATE"
        elif "WARNING" in sev:
            r.status = "WARNING"
        else:
            r.status = "VALID"
    if b.status == "STAGED":
        b.status = "VALIDATED"


def counts(b):
    rows = db.session.query(ImportStagingRecord.status, func.count()).filter_by(batch_id=b.id) \
        .group_by(ImportStagingRecord.status).all()
    return {s: n for s, n in rows}


def get_batch(bid) -> ImportBatch:
    b = db.session.get(ImportBatch, bid)
    if not b:
        raise ApiError(404, "Import batch not found.", "not_found")
    return b


# ---------------------------------------------------------------- endpoints

@bp.get("/entities")
@require("imports.manage")
def entities():
    order = ["sites", "equipment", "interfaces", "subnets", "ip_addresses", "vlans", "clients", "services"]
    return jsonify([{"id": k, "title": SPECS[k]["title"], "step": i + 1,
                     "fields": [f.__dict__ for f in SPECS[k]["fields"]]} for i, k in enumerate(order)])


@bp.get("")
@require("imports.manage")
def list_batches():
    q = ImportBatch.query.order_by(ImportBatch.created_at.desc())
    return jsonify(paginated(q, lambda b: b.to_dict() | {"counts": counts(b)}))


@bp.post("")
@require("imports.manage")
def upload():
    entity = request.form.get("entity_type")
    if entity not in SPECS:
        raise ValidationError({"entity_type": "Choose what this file contains."})
    f = request.files.get("file")
    if not f:
        raise ValidationError({"file": "Choose a file."})
    parsed = parse_upload(f, request.form.get("sheet") or None)
    if parsed.get("needs_sheet"):
        return jsonify(parsed)
    source_kind = "GRIST_CSV" if request.form.get("source") == "grist" and parsed["kind"] == "CSV" else parsed["kind"]
    b = ImportBatch(entity_type=entity, source_file=parsed["file"][:255], source_sheet=parsed["sheet"],
                    source_kind=source_kind, columns=parsed["columns"], created_by_id=g.user.id)
    db.session.add(b)
    db.session.flush()
    for n, raw in parsed["records"]:
        db.session.add(ImportStagingRecord(batch_id=b.id, row_number=n, raw=raw))
    for target, col in suggest_mapping(entity, parsed["columns"]).items():
        db.session.add(ImportFieldMapping(batch_id=b.id, source_column=col, target_field=target))
    db.session.flush()
    revalidate(b)
    audit.record("IMPORT_STAGE", "import_batch", b.id, f"{b.source_file} → {entity}", {"rows": len(parsed["records"])})
    db.session.commit()
    return jsonify(b.to_dict() | {"counts": counts(b)}), 201


@bp.get("/<int:bid>")
@require("imports.manage")
def get_one(bid):
    b = get_batch(bid)
    return jsonify(b.to_dict() | {"counts": counts(b), "mapping": mapping_of(b),
                                  "fields": [f.__dict__ for f in SPECS[b.entity_type]["fields"]]})


@bp.get("/<int:bid>/records")
@require("imports.manage")
def records(bid):
    b = get_batch(bid)
    q = ImportStagingRecord.query.filter_by(batch_id=b.id)
    if st := request.args.get("status"):
        q = q.filter(ImportStagingRecord.status.in_(st.split(",")))
    res = paginated(q.order_by(ImportStagingRecord.row_number), lambda r: r)
    errs = {}
    for e in ImportError_.query.filter(ImportError_.record_id.in_([r.id for r in res["items"]] or [0])):
        errs.setdefault(e.record_id, []).append(e.to_dict())
    res["items"] = [r.to_dict(errs.get(r.id)) for r in res["items"]]
    return jsonify(res)


@bp.put("/<int:bid>/mapping")
@require("imports.manage")
def set_mapping(bid):
    b = get_batch(bid)
    if b.status == "CANCELLED":
        raise ApiError(409, "This batch is cancelled.", "conflict")
    mp = (request.get_json(silent=True) or {}).get("mapping") or {}
    keys = {f.key for f in SPECS[b.entity_type]["fields"]}
    bad = {k: "Unknown column." for k, col in mp.items() if col and col not in b.columns}
    if bad or set(mp) - keys:
        raise ValidationError(bad or {"mapping": "Unknown target field."})
    ImportFieldMapping.query.filter_by(batch_id=b.id).delete()
    for k, col in mp.items():
        if col:
            db.session.add(ImportFieldMapping(batch_id=b.id, source_column=col, target_field=k))
    db.session.flush()
    revalidate(b)
    audit.record("IMPORT_MAPPING", "import_batch", b.id, b.source_file, {"mapping": mp})
    db.session.commit()
    return jsonify(b.to_dict() | {"counts": counts(b), "mapping": mapping_of(b)})


@bp.patch("/<int:bid>/records/<int:rid>")
@require("imports.manage")
def correct(bid, rid):
    b = get_batch(bid)
    r = ImportStagingRecord.query.filter_by(id=rid, batch_id=b.id).first()
    if not r:
        raise ApiError(404, "Record not found.", "not_found")
    if r.status == "IMPORTED":
        raise ApiError(409, "Already imported; edit the record in the application.", "conflict")
    data = request.get_json(silent=True) or {}
    ov = {k: v for k, v in (data.get("overrides") or {}).items() if v not in (None,)}
    keys = {f.key for f in SPECS[b.entity_type]["fields"]}
    ov = {k: str(v) for k, v in ov.items() if k in keys and str(v).strip() != ""}
    if data.get("skip"):
        ov["_skip"] = True
    r.overrides = ov or None
    revalidate(b, [r])
    audit.record("IMPORT_CORRECTION", "import_batch", b.id, f"{b.source_file} row {r.row_number}", {"overrides": ov})
    db.session.commit()
    errs = [e.to_dict() for e in ImportError_.query.filter_by(record_id=r.id)]
    return jsonify(r.to_dict(errs) | {"batch_counts": counts(b)})


@bp.post("/<int:bid>/revalidate")
@require("imports.manage")
def revalidate_all(bid):
    b = get_batch(bid)
    revalidate(b)
    db.session.commit()
    return jsonify(b.to_dict() | {"counts": counts(b)})


@bp.post("/<int:bid>/commit")
@require("imports.manage")
def commit(bid):
    b = get_batch(bid)
    if b.status == "CANCELLED":
        raise ApiError(409, "This batch is cancelled.", "conflict")
    include_warnings = (request.get_json(silent=True) or {}).get("include_warnings", True)
    revalidate(b)  # data may have changed since staging
    statuses = ("VALID", "WARNING") if include_warnings else ("VALID",)
    recs = ImportStagingRecord.query.filter(ImportStagingRecord.batch_id == b.id,
                                            ImportStagingRecord.status.in_(statuses)).order_by(ImportStagingRecord.row_number).all()
    imported = 0
    try:
        for r in recs:
            r.target_id = commit_record(b.entity_type, r.mapped)
            r.target_type, r.status = b.entity_type, "IMPORTED"
            imported += 1
    except Exception as e:  # any failure rolls back the whole commit
        db.session.rollback()
        raise ApiError(409, f"Commit aborted at row {r.row_number}; nothing was imported. ({str(e)[:200]})", "commit_failed")
    b.status, b.committed_at = "COMMITTED", utcnow()
    b.summary = {"imported": imported, **{k: v for k, v in counts(b).items()}}
    audit.record("IMPORT_COMMIT", "import_batch", b.id, f"{b.source_file} → {b.entity_type}", b.summary)
    db.session.commit()
    return jsonify(b.to_dict() | {"counts": counts(b), "imported": imported})


@bp.post("/<int:bid>/cancel")
@require("imports.manage")
def cancel(bid):
    b = get_batch(bid)
    b.status = "CANCELLED"
    audit.record("IMPORT_CANCEL", "import_batch", b.id, b.source_file)
    db.session.commit()
    return jsonify(b.to_dict())


@bp.get("/<int:bid>/report")
@require("imports.manage")
def report(bid):
    b = get_batch(bid)
    errs = {}
    for e in ImportError_.query.filter_by(batch_id=b.id):
        errs.setdefault(e.record_id, []).append(f"{e.severity}: {e.message}")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["source_file", "sheet", "row", "status", "target_type", "target_id", "messages", *b.columns])
    for r in ImportStagingRecord.query.filter_by(batch_id=b.id).order_by(ImportStagingRecord.row_number):
        w.writerow([b.source_file, b.source_sheet or "", r.row_number, r.status, r.target_type or "", r.target_id or "",
                    " | ".join(errs.get(r.id, [])), *[r.raw.get(c, "") for c in b.columns]])
    return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="import-{b.id}-report.csv"'})
