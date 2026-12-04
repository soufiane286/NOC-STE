from flask import Blueprint, jsonify, request
from sqlalchemy import func, or_

from .. import audit
from ..auth import require
from ..errors import ApiError
from ..extensions import db
from ..models import OPERATIONAL_STATUSES, SITE_CATEGORIES, Equipment, Location, Site, SiteLink, utcnow
from ..validation import F, json_body, paginated, validate

bp = Blueprint("sites", __name__, url_prefix="/api/sites")

SCHEMA = {
    "name": F("str", required=True, max_len=128),
    "code": F("str", required=True, max_len=32, upper=True),
    "city": F("str", max_len=100),
    "region": F("str", max_len=100),
    "address": F("str", max_len=255),
    "latitude": F("float", min=-90, max=90),
    "longitude": F("float", min=-180, max=180),
    "category": F("enum", required=True, choices=SITE_CATEGORIES),
    "description": F("text", max_len=5000),
}
FIELDS = list(SCHEMA)
STATUS_SCHEMA = {"status": F("enum", required=True, choices=OPERATIONAL_STATUSES), "status_note": F("str", max_len=255)}
LINK_TYPES = ("FIBER", "MICROWAVE", "COPPER", "LEASED_LINE", "SATELLITE", "LOGICAL", "OTHER")


def get_site(site_id) -> Site:
    s = db.session.get(Site, site_id)
    if not s:
        raise ApiError(404, "Site not found.", "not_found")
    return s


def _coords_pair(v: dict, site: Site | None = None):
    lat = v.get("latitude", site.latitude if site else None)
    lng = v.get("longitude", site.longitude if site else None)
    if (lat is None) != (lng is None):
        from ..errors import ValidationError

        raise ValidationError({"latitude": "Provide both latitude and longitude, or neither."})


def _equipment_counts(site_ids):
    if not site_ids:
        return {}
    rows = (
        db.session.query(Equipment.site_id, func.count(Equipment.id))
        .filter(Equipment.site_id.in_(site_ids))
        .group_by(Equipment.site_id)
        .all()
    )
    return dict(rows)


@bp.get("")
@require("infra.view")
def list_sites():
    q = Site.query
    if s := request.args.get("q", "").strip():
        like = f"%{s}%"
        q = q.filter(or_(Site.name.ilike(like), Site.code.ilike(like), Site.city.ilike(like), Site.address.ilike(like)))
    for key, col in (("category", Site.category), ("status", Site.status), ("city", Site.city)):
        if val := request.args.get(key):
            q = q.filter(col == val)
    if request.args.get("has_coordinates") == "1":
        q = q.filter(Site.latitude.isnot(None))
    sort = request.args.get("sort", "name")
    col = {"name": Site.name, "code": Site.code, "city": Site.city, "status": Site.status,
           "updated": Site.updated_at.desc()}.get(sort, Site.name)
    result = paginated(q.order_by(col, Site.id), lambda x: x)
    counts = _equipment_counts([x.id for x in result["items"]])
    result["items"] = [x.to_dict({"equipment_count": counts.get(x.id, 0)}) for x in result["items"]]
    return jsonify(result)


@bp.get("/options")
@require("infra.view")
def site_options():
    """Lightweight list for dropdowns."""
    rows = Site.query.order_by(Site.name).with_entities(Site.id, Site.name, Site.code, Site.city).all()
    return jsonify([{"id": r.id, "name": r.name, "code": r.code, "city": r.city} for r in rows])


@bp.get("/cities")
@require("infra.view")
def cities():
    rows = db.session.query(Site.city).filter(Site.city.isnot(None)).distinct().order_by(Site.city).all()
    return jsonify([r[0] for r in rows if r[0]])


@bp.get("/<int:site_id>")
@require("infra.view")
def get_one(site_id):
    s = get_site(site_id)
    by_type = (
        db.session.query(Equipment.equipment_type_id, func.count(Equipment.id))
        .filter(Equipment.site_id == s.id)
        .group_by(Equipment.equipment_type_id)
        .all()
    )
    links = SiteLink.query.filter(or_(SiteLink.site_a_id == s.id, SiteLink.site_b_id == s.id)).all()
    from ..models import EquipmentType

    types = {t.id: t for t in EquipmentType.query.all()}
    return jsonify({
        **s.to_dict({"equipment_count": sum(c for _, c in by_type)}),
        "equipment_by_type": [
            {"code": types[t].code, "name": types[t].name, "count": c} for t, c in by_type if t in types
        ],
        "locations": [loc.to_dict() | {"racks": [r.to_dict() for r in loc.racks]} for loc in s.locations],
        "links": [link.to_dict(s.id) for link in links],
    })


@bp.post("")
@require("infra.manage")
def create():
    v = validate(json_body(), SCHEMA)
    _coords_pair(v)
    s = Site(**v, status="UNKNOWN", status_source="MANUAL")
    db.session.add(s)
    db.session.flush()
    audit.record("CREATE", "site", s.id, f"{s.code} — {s.name}", audit.snapshot(s, FIELDS))
    db.session.commit()
    return jsonify(s.to_dict({"equipment_count": 0})), 201


@bp.put("/<int:site_id>")
@require("infra.manage")
def update(site_id):
    data = json_body()
    s = get_site(site_id)
    _check_version(s, data)
    v = validate(data, SCHEMA, partial=True)
    _coords_pair(v, s)
    before = audit.snapshot(s, FIELDS)
    for k, val in v.items():
        setattr(s, k, val)
    db.session.flush()
    if changes := audit.diff(before, audit.snapshot(s, FIELDS)):
        audit.record("UPDATE", "site", s.id, f"{s.code} — {s.name}", changes)
    db.session.commit()
    return jsonify(s.to_dict())


@bp.patch("/<int:site_id>/status")
@require("infra.status")
def update_status(site_id):
    s = get_site(site_id)
    v = validate(json_body(), STATUS_SCHEMA)
    before = {"status": s.status}
    s.status, s.status_note = v["status"], v.get("status_note")
    s.status_source, s.status_updated_at = "MANUAL", utcnow()
    audit.record("STATUS_CHANGE", "site", s.id, f"{s.code} — {s.name}",
                 audit.diff(before, {"status": s.status}) | ({"note": v["status_note"]} if v.get("status_note") else {}))
    db.session.commit()
    return jsonify(s.to_dict())


@bp.delete("/<int:site_id>")
@require("infra.manage")
def delete(site_id):
    s = get_site(site_id)
    blockers = {
        "equipment": s.equipment.count(),
        "locations": s.locations.count(),
        "client accesses": _count("ClientAccess", "site_id", s.id),
        "VLAN scopes": _count("VlanScope", "site_id", s.id),
    }
    blockers = {k: c for k, c in blockers.items() if c}
    if blockers:
        detail = ", ".join(f"{c} {k}" for k, c in blockers.items())
        raise ApiError(409, f"Cannot delete: the site still has {detail}. Remove or move them first.", "in_use",
                       {"blockers": blockers})
    audit.record("DELETE", "site", s.id, f"{s.code} — {s.name}", audit.snapshot(s, FIELDS))
    SiteLink.query.filter(or_(SiteLink.site_a_id == s.id, SiteLink.site_b_id == s.id)).delete()
    db.session.delete(s)
    db.session.commit()
    return "", 204


# ---- site relationships -------------------------------------------------------------------

@bp.post("/<int:site_id>/links")
@require("infra.manage")
def add_link(site_id):
    s = get_site(site_id)
    v = validate(json_body(), {
        "other_site_id": F("fk", required=True),
        "link_type": F("enum", required=True, choices=LINK_TYPES),
        "description": F("str", max_len=255),
    })
    other = get_site(v["other_site_id"])
    if other.id == s.id:
        raise ApiError(400, "A site cannot be linked to itself.", "bad_request")
    a, b = sorted((s.id, other.id))  # store each pair once, in canonical order
    if SiteLink.query.filter_by(site_a_id=a, site_b_id=b, link_type=v["link_type"]).first():
        raise ApiError(409, "This relationship is already documented.", "duplicate")
    link = SiteLink(site_a_id=a, site_b_id=b, link_type=v["link_type"], description=v.get("description"))
    db.session.add(link)
    db.session.flush()
    audit.record("CREATE", "site_link", link.id, f"{s.code} ↔ {other.code}", {"link_type": v["link_type"]})
    db.session.commit()
    return jsonify(link.to_dict(s.id)), 201


@bp.delete("/<int:site_id>/links/<int:link_id>")
@require("infra.manage")
def delete_link(site_id, link_id):
    link = db.session.get(SiteLink, link_id)
    if not link or site_id not in (link.site_a_id, link.site_b_id):
        raise ApiError(404, "Relationship not found.", "not_found")
    audit.record("DELETE", "site_link", link.id, f"{link.site_a.code} ↔ {link.site_b.code}")
    db.session.delete(link)
    db.session.commit()
    return "", 204


def _check_version(obj, data):
    rv = data.get("row_version")
    if rv is None:
        raise ApiError(400, "row_version is required for updates.", "bad_request")
    if int(rv) != obj.row_version:
        raise ApiError(409, "This record was modified by someone else. Reload and try again.", "stale_record")


__all__ = ["bp", "get_site", "_check_version", "Location"]


def _count(model_name, col, val):
    from .. import models

    m = getattr(models, model_name)
    return m.query.filter(getattr(m, col) == val).count()
