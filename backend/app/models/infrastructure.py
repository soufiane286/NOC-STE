from ..extensions import db
from .base import OperationalStatusMixin, TimestampMixin, utcnow
from .identity import _iso

SITE_CATEGORIES = (
    "CORE", "POP", "DATA_CENTER", "CENTRAL_OFFICE", "AGGREGATION", "ACCESS", "RADIO_SITE", "CUSTOMER", "OFFICE", "OTHER",
)


class Site(TimestampMixin, OperationalStatusMixin, db.Model):
    __tablename__ = "sites"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), nullable=False, index=True)
    code = db.Column(db.String(32), nullable=False, unique=True)
    city = db.Column(db.String(100), index=True)
    region = db.Column(db.String(100))
    address = db.Column(db.String(255))
    latitude = db.Column(db.Numeric(9, 6))
    longitude = db.Column(db.Numeric(9, 6))
    category = db.Column(db.Enum(*SITE_CATEGORIES, name="site_category"), nullable=False, default="OTHER", index=True)
    description = db.Column(db.Text)
    row_version = db.Column(db.Integer, nullable=False, default=1)

    __mapper_args__ = {"version_id_col": row_version}

    def to_dict(self, counts=None):
        d = {
            "id": self.id,
            "name": self.name,
            "code": self.code,
            "city": self.city,
            "region": self.region,
            "address": self.address,
            "latitude": float(self.latitude) if self.latitude is not None else None,
            "longitude": float(self.longitude) if self.longitude is not None else None,
            "category": self.category,
            "description": self.description,
            "row_version": self.row_version,
            "created_at": _iso(self.created_at),
            "updated_at": _iso(self.updated_at),
            **self.status_dict(),
        }
        if counts is not None:
            d.update(counts)
        return d


class SiteLink(TimestampMixin, db.Model):
    """A documented relationship between two sites (e.g. fibre route, microwave hop)."""

    __tablename__ = "site_links"
    id = db.Column(db.Integer, primary_key=True)
    site_a_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="CASCADE"), nullable=False, index=True)
    site_b_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="CASCADE"), nullable=False, index=True)
    link_type = db.Column(db.String(40), nullable=False, default="OTHER")
    description = db.Column(db.String(255))

    site_a = db.relationship("Site", foreign_keys=[site_a_id])
    site_b = db.relationship("Site", foreign_keys=[site_b_id])

    __table_args__ = (
        db.UniqueConstraint("site_a_id", "site_b_id", "link_type", name="uq_site_links_pair"),
        db.CheckConstraint("site_a_id <> site_b_id", name="not_self"),
    )

    def to_dict(self, perspective_site_id=None):
        other = self.site_b if perspective_site_id == self.site_a_id else self.site_a
        return {
            "id": self.id,
            "site_a": {"id": self.site_a.id, "name": self.site_a.name, "code": self.site_a.code},
            "site_b": {"id": self.site_b.id, "name": self.site_b.name, "code": self.site_b.code},
            "other_site": {"id": other.id, "name": other.name, "code": other.code} if perspective_site_id else None,
            "link_type": self.link_type,
            "description": self.description,
        }


LOCATION_KINDS = ("DATA_CENTER", "EQUIPMENT_ROOM", "SHELTER", "CABINET_AREA", "OTHER")


class Location(TimestampMixin, db.Model):
    """A data center / equipment room inside a site."""

    __tablename__ = "locations"
    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="RESTRICT"), nullable=False, index=True)
    name = db.Column(db.String(128), nullable=False)
    kind = db.Column(db.Enum(*LOCATION_KINDS, name="location_kind"), nullable=False, default="EQUIPMENT_ROOM")
    floor = db.Column(db.String(40))
    description = db.Column(db.String(255))

    site = db.relationship("Site", backref=db.backref("locations", lazy="dynamic"))

    __table_args__ = (db.UniqueConstraint("site_id", "name", name="uq_locations_site_name"),)

    def to_dict(self):
        return {
            "id": self.id,
            "site_id": self.site_id,
            "name": self.name,
            "kind": self.kind,
            "floor": self.floor,
            "description": self.description,
        }


class Rack(TimestampMixin, db.Model):
    __tablename__ = "racks"
    id = db.Column(db.Integer, primary_key=True)
    location_id = db.Column(db.Integer, db.ForeignKey("locations.id", ondelete="RESTRICT"), nullable=False, index=True)
    name = db.Column(db.String(64), nullable=False)
    height_u = db.Column(db.SmallInteger, nullable=False, default=42)
    width_mm = db.Column(db.SmallInteger)
    depth_mm = db.Column(db.SmallInteger)
    description = db.Column(db.String(255))

    location = db.relationship("Location", backref=db.backref("racks", lazy="dynamic"))

    __table_args__ = (
        db.UniqueConstraint("location_id", "name", name="uq_racks_location_name"),
        db.CheckConstraint("height_u BETWEEN 1 AND 60", name="height_range"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "location_id": self.location_id,
            "location_name": self.location.name,
            "site_id": self.location.site_id,
            "name": self.name,
            "height_u": self.height_u,
            "width_mm": self.width_mm,
            "depth_mm": self.depth_mm,
            "description": self.description,
        }


EQUIPMENT_DOMAINS = ("TELECOM", "IT")


class EquipmentType(TimestampMixin, db.Model):
    """Configurable equipment categories (PE, AGG, ITN, RAX, Router, ...)."""

    __tablename__ = "equipment_types"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(32), nullable=False, unique=True)
    name = db.Column(db.String(64), nullable=False, unique=True)
    domain = db.Column(db.Enum(*EQUIPMENT_DOMAINS, name="equipment_domain"), nullable=False, default="TELECOM")
    description = db.Column(db.String(255))
    color = db.Column(db.String(9))  # used by topology/map visuals later
    sort_order = db.Column(db.SmallInteger, nullable=False, default=100)
    is_system = db.Column(db.Boolean, nullable=False, default=False)

    def to_dict(self):
        return {
            "id": self.id,
            "code": self.code,
            "name": self.name,
            "domain": self.domain,
            "description": self.description,
            "color": self.color,
            "sort_order": self.sort_order,
            "is_system": self.is_system,
        }


VENDOR_KINDS = ("MANUFACTURER", "SUPPLIER", "INTEGRATOR", "SERVICE_PROVIDER", "OTHER")


class Manufacturer(TimestampMixin, db.Model):
    """Vendor directory (manufacturers, suppliers, integrators) with support contacts."""

    __tablename__ = "manufacturers"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True)
    kind = db.Column(db.Enum(*VENDOR_KINDS, name="vendor_kind"), nullable=False, default="MANUFACTURER",
                     server_default="MANUFACTURER")
    website = db.Column(db.String(255))
    account_number = db.Column(db.String(100))
    contact_name = db.Column(db.String(128))
    contact_email = db.Column(db.String(255))
    contact_phone = db.Column(db.String(40))
    support_phone = db.Column(db.String(40))
    support_email = db.Column(db.String(255))
    support_portal = db.Column(db.String(255))
    escalation_notes = db.Column(db.Text)
    notes = db.Column(db.Text)

    FIELDS = ("name", "kind", "website", "account_number", "contact_name", "contact_email", "contact_phone",
              "support_phone", "support_email", "support_portal", "escalation_notes", "notes")

    def to_dict(self, extra=None):
        d = {"id": self.id, **{f: getattr(self, f) for f in self.FIELDS}}
        if extra:
            d.update(extra)
        return d


class Equipment(TimestampMixin, OperationalStatusMixin, db.Model):
    __tablename__ = "equipment"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), nullable=False, index=True)
    hostname = db.Column(db.String(128), unique=True)
    asset_ref = db.Column(db.String(64), unique=True)
    equipment_type_id = db.Column(
        db.Integer, db.ForeignKey("equipment_types.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    manufacturer_id = db.Column(db.Integer, db.ForeignKey("manufacturers.id", ondelete="RESTRICT"), index=True)
    model = db.Column(db.String(100))
    serial_number = db.Column(db.String(100), unique=True)
    hardware_version = db.Column(db.String(64))
    software_version = db.Column(db.String(64))
    management_ip = db.Column(db.String(45), index=True)
    mac_address = db.Column(db.String(17))
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="RESTRICT"), nullable=False, index=True)
    location_id = db.Column(db.Integer, db.ForeignKey("locations.id", ondelete="RESTRICT"), index=True)
    rack_id = db.Column(db.Integer, db.ForeignKey("racks.id", ondelete="RESTRICT"), index=True)
    rack_position = db.Column(db.SmallInteger)  # lowest U occupied
    rack_units = db.Column(db.SmallInteger, nullable=False, default=1)
    installation_date = db.Column(db.Date)
    warranty_expiration = db.Column(db.Date)
    support_contract_ref = db.Column(db.String(100))   # vendor support / maintenance contract
    support_expiration = db.Column(db.Date)            # end of vendor support for this unit
    description = db.Column(db.Text)
    row_version = db.Column(db.Integer, nullable=False, default=1)

    equipment_type = db.relationship("EquipmentType", lazy="joined")
    manufacturer = db.relationship("Manufacturer", lazy="joined")
    site = db.relationship("Site", lazy="joined", backref=db.backref("equipment", lazy="dynamic"))
    location = db.relationship("Location", lazy="joined")
    rack = db.relationship("Rack", lazy="joined", backref=db.backref("equipment", lazy="dynamic"))

    __mapper_args__ = {"version_id_col": row_version}
    __table_args__ = (
        db.CheckConstraint("rack_units BETWEEN 1 AND 60", name="rack_units_range"),
        db.Index("ix_equipment_rack_pos", "rack_id", "rack_position"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "hostname": self.hostname,
            "asset_ref": self.asset_ref,
            "equipment_type": {
                "id": self.equipment_type.id,
                "code": self.equipment_type.code,
                "name": self.equipment_type.name,
                "color": self.equipment_type.color,
            },
            "manufacturer": {"id": self.manufacturer.id, "name": self.manufacturer.name} if self.manufacturer else None,
            "model": self.model,
            "serial_number": self.serial_number,
            "hardware_version": self.hardware_version,
            "software_version": self.software_version,
            "management_ip": self.management_ip,
            "mac_address": self.mac_address,
            "site": {"id": self.site.id, "name": self.site.name, "code": self.site.code},
            "location": {"id": self.location.id, "name": self.location.name} if self.location else None,
            "rack": {"id": self.rack.id, "name": self.rack.name, "height_u": self.rack.height_u} if self.rack else None,
            "rack_position": self.rack_position,
            "rack_units": self.rack_units,
            "installation_date": self.installation_date.isoformat() if self.installation_date else None,
            "warranty_expiration": self.warranty_expiration.isoformat() if self.warranty_expiration else None,
            "support_contract_ref": self.support_contract_ref,
            "support_expiration": self.support_expiration.isoformat() if self.support_expiration else None,
            "description": self.description,
            "row_version": self.row_version,
            "created_at": _iso(self.created_at),
            "updated_at": _iso(self.updated_at),
            **self.status_dict(),
        }


class Document(db.Model):
    __tablename__ = "documents"
    id = db.Column(db.Integer, primary_key=True)
    equipment_id = db.Column(db.Integer, db.ForeignKey("equipment.id", ondelete="CASCADE"), index=True)
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="CASCADE"), index=True)
    incident_id = db.Column(db.Integer, db.ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    original_name = db.Column(db.String(255), nullable=False)
    stored_name = db.Column(db.String(64), nullable=False, unique=True)
    content_type = db.Column(db.String(100))
    size_bytes = db.Column(db.Integer, nullable=False)
    sha256 = db.Column(db.String(64), nullable=False)
    description = db.Column(db.String(255))
    uploaded_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    uploaded_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    uploaded_by = db.relationship("User")

    def to_dict(self):
        return {
            "id": self.id,
            "original_name": self.original_name,
            "content_type": self.content_type,
            "size_bytes": self.size_bytes,
            "description": self.description,
            "uploaded_by": self.uploaded_by.username if self.uploaded_by else None,
            "uploaded_at": _iso(self.uploaded_at),
        }
