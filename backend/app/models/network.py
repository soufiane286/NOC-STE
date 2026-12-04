"""Phase 2 — network resources: interfaces, connections, relationships, IPAM, VLANs, topology layouts."""
from ..extensions import db
from .base import OperationalStatusMixin, TimestampMixin, utcnow
from .identity import _iso

INTERFACE_TYPES = (
    "ETHERNET", "FAST_ETHERNET", "GIGABIT_ETHERNET", "TEN_GIGABIT_ETHERNET", "FIBER", "SFP", "SFP_PLUS",
    "E1", "TDM", "SERIAL", "LOGICAL", "OTHER",
)
ALLOCATION_STATUSES = ("FREE", "RESERVED", "ASSIGNED", "OUT_OF_SERVICE", "NEEDS_VALIDATION")
ADMIN_STATUSES = ("UP", "DOWN")


class Interface(TimestampMixin, OperationalStatusMixin, db.Model):
    __tablename__ = "interfaces"
    id = db.Column(db.Integer, primary_key=True)
    equipment_id = db.Column(db.Integer, db.ForeignKey("equipment.id", ondelete="CASCADE"), nullable=False, index=True)
    name = db.Column(db.String(64), nullable=False)
    if_type = db.Column(db.Enum(*INTERFACE_TYPES, name="interface_type"), nullable=False, default="GIGABIT_ETHERNET")
    speed_mbps = db.Column(db.Integer)
    mac_address = db.Column(db.String(17))
    admin_status = db.Column(db.Enum(*ADMIN_STATUSES, name="admin_status"), nullable=False, default="UP")
    allocation_status = db.Column(db.Enum(*ALLOCATION_STATUSES, name="allocation_status"), nullable=False,
                                  default="FREE", index=True)
    # Set while a reservation holds this port: the unique key makes a double hold impossible at DB level.
    held_by_reservation_id = db.Column(db.Integer, db.ForeignKey("reservations.id", ondelete="SET NULL",
                                                                 use_alter=True, name="fk_interfaces_held_by"),
                                       unique=True)
    is_shared = db.Column(db.Boolean, nullable=False, default=False)  # e.g. trunk carrying several client VLANs
    description = db.Column(db.String(255))
    row_version = db.Column(db.Integer, nullable=False, default=1)

    equipment = db.relationship("Equipment", backref=db.backref("interfaces", lazy="dynamic", cascade="all, delete-orphan", passive_deletes=True))

    __mapper_args__ = {"version_id_col": row_version}
    __table_args__ = (db.UniqueConstraint("equipment_id", "name", name="uq_interfaces_equipment_name"),)

    def to_dict(self, extra=None):
        d = {
            "id": self.id,
            "equipment": {"id": self.equipment.id, "name": self.equipment.name, "site_id": self.equipment.site_id,
                          "type": self.equipment.equipment_type.code},
            "name": self.name,
            "if_type": self.if_type,
            "speed_mbps": self.speed_mbps,
            "mac_address": self.mac_address,
            "admin_status": self.admin_status,
            "allocation_status": self.allocation_status,
            "is_shared": self.is_shared,
            "held_by_reservation_id": self.held_by_reservation_id,
            "description": self.description,
            "row_version": self.row_version,
            **self.status_dict(),
        }
        if extra:
            d.update(extra)
        return d


CONNECTION_KINDS = ("PHYSICAL", "LOGICAL")
LINK_TECHNOLOGIES = ("ETHERNET", "FIBER", "E1", "SERIAL", "MICROWAVE", "COPPER", "MPLS", "OTHER")


class Connection(TimestampMixin, OperationalStatusMixin, db.Model):
    __tablename__ = "connections"
    id = db.Column(db.Integer, primary_key=True)
    a_equipment_id = db.Column(db.Integer, db.ForeignKey("equipment.id", ondelete="CASCADE"), nullable=False, index=True)
    a_interface_id = db.Column(db.Integer, db.ForeignKey("interfaces.id", ondelete="SET NULL"), index=True)
    b_equipment_id = db.Column(db.Integer, db.ForeignKey("equipment.id", ondelete="CASCADE"), nullable=False, index=True)
    b_interface_id = db.Column(db.Integer, db.ForeignKey("interfaces.id", ondelete="SET NULL"), index=True)
    kind = db.Column(db.Enum(*CONNECTION_KINDS, name="connection_kind"), nullable=False, default="PHYSICAL")
    technology = db.Column(db.Enum(*LINK_TECHNOLOGIES, name="link_technology"), nullable=False, default="ETHERNET")
    bandwidth_mbps = db.Column(db.Integer)
    description = db.Column(db.String(255))

    a_equipment = db.relationship("Equipment", foreign_keys=[a_equipment_id], lazy="joined")
    b_equipment = db.relationship("Equipment", foreign_keys=[b_equipment_id], lazy="joined")
    a_interface = db.relationship("Interface", foreign_keys=[a_interface_id], lazy="joined")
    b_interface = db.relationship("Interface", foreign_keys=[b_interface_id], lazy="joined")

    __table_args__ = (db.CheckConstraint("a_equipment_id <> b_equipment_id", name="not_self"),)

    def to_dict(self):
        def end(e, i):
            return {"equipment": {"id": e.id, "name": e.name, "type": e.equipment_type.code, "site_id": e.site_id},
                    "interface": {"id": i.id, "name": i.name} if i else None}
        return {
            "id": self.id,
            "a": end(self.a_equipment, self.a_interface),
            "b": end(self.b_equipment, self.b_interface),
            "kind": self.kind,
            "technology": self.technology,
            "bandwidth_mbps": self.bandwidth_mbps,
            "description": self.description,
            **self.status_dict(),
        }


RELATIONSHIP_TYPES = ("UPLINK", "BACKUP_UPLINK", "MEMBER_OF", "PEER", "MANAGED_BY", "OTHER")


class EquipmentRelationship(TimestampMixin, db.Model):
    """Documented logical relationship (e.g. ITN 'UPLINK' → AGG), independent of cabling."""

    __tablename__ = "equipment_relationships"
    id = db.Column(db.Integer, primary_key=True)
    from_equipment_id = db.Column(db.Integer, db.ForeignKey("equipment.id", ondelete="CASCADE"), nullable=False, index=True)
    to_equipment_id = db.Column(db.Integer, db.ForeignKey("equipment.id", ondelete="CASCADE"), nullable=False, index=True)
    relation_type = db.Column(db.Enum(*RELATIONSHIP_TYPES, name="relationship_type"), nullable=False)
    description = db.Column(db.String(255))

    from_equipment = db.relationship("Equipment", foreign_keys=[from_equipment_id], lazy="joined")
    to_equipment = db.relationship("Equipment", foreign_keys=[to_equipment_id], lazy="joined")

    __table_args__ = (
        db.UniqueConstraint("from_equipment_id", "to_equipment_id", "relation_type", name="uq_equipment_relationships_triple"),
        db.CheckConstraint("from_equipment_id <> to_equipment_id", name="not_self"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "from": {"id": self.from_equipment.id, "name": self.from_equipment.name, "type": self.from_equipment.equipment_type.code},
            "to": {"id": self.to_equipment.id, "name": self.to_equipment.name, "type": self.to_equipment.equipment_type.code},
            "relation_type": self.relation_type,
            "description": self.description,
        }


# ---------------------------------------------------------------- IPAM

class Subnet(TimestampMixin, db.Model):
    __tablename__ = "subnets"
    id = db.Column(db.Integer, primary_key=True)
    cidr = db.Column(db.String(49), nullable=False)
    version = db.Column(db.SmallInteger, nullable=False)
    network_domain = db.Column(db.String(64), nullable=False, default="GLOBAL")  # VRF / routing domain
    name = db.Column(db.String(128))
    purpose = db.Column(db.String(40))  # MANAGEMENT, CLIENT_POOL, P2P, LOOPBACK, OTHER
    is_pool = db.Column(db.Boolean, nullable=False, default=False)  # pool available for client allocation
    gateway = db.Column(db.String(45))
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="SET NULL"), index=True)
    parent_id = db.Column(db.Integer, db.ForeignKey("subnets.id", ondelete="SET NULL"), index=True)
    description = db.Column(db.String(255))

    site = db.relationship("Site")

    __table_args__ = (db.UniqueConstraint("network_domain", "cidr", name="uq_subnets_domain_cidr"),)

    def to_dict(self, extra=None):
        d = {
            "id": self.id, "cidr": self.cidr, "version": self.version, "network_domain": self.network_domain,
            "name": self.name, "purpose": self.purpose, "is_pool": self.is_pool, "gateway": self.gateway,
            "site": {"id": self.site.id, "code": self.site.code} if self.site else None,
            "parent_id": self.parent_id, "description": self.description,
        }
        if extra:
            d.update(extra)
        return d


IP_STATUSES = ("RESERVED", "ASSIGNED", "DEPRECATED", "NEEDS_VALIDATION")


class IPAddress(TimestampMixin, db.Model):
    __tablename__ = "ip_addresses"
    id = db.Column(db.Integer, primary_key=True)
    address = db.Column(db.String(45), nullable=False)
    network_domain = db.Column(db.String(64), nullable=False, default="GLOBAL")
    subnet_id = db.Column(db.Integer, db.ForeignKey("subnets.id", ondelete="RESTRICT"), index=True)
    status = db.Column(db.Enum(*IP_STATUSES, name="ip_status"), nullable=False, default="ASSIGNED", index=True)
    equipment_id = db.Column(db.Integer, db.ForeignKey("equipment.id", ondelete="SET NULL"), index=True)
    interface_id = db.Column(db.Integer, db.ForeignKey("interfaces.id", ondelete="SET NULL"), index=True)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id", ondelete="SET NULL"), index=True)
    client_access_id = db.Column(db.Integer, db.ForeignKey("client_accesses.id", ondelete="SET NULL"), index=True)
    connection_id = db.Column(db.Integer, db.ForeignKey("connections.id", ondelete="SET NULL"), index=True)
    reservation_id = db.Column(db.Integer, db.ForeignKey("reservations.id", ondelete="SET NULL", use_alter=True,
                                                         name="fk_ip_addresses_reservation"), index=True)
    role = db.Column(db.String(30))  # PRIMARY, GATEWAY, LOOPBACK, CLIENT_WAN, ...
    dns_name = db.Column(db.String(255))
    description = db.Column(db.String(255))

    subnet = db.relationship("Subnet", backref=db.backref("addresses", lazy="dynamic"))
    equipment = db.relationship("Equipment")
    interface = db.relationship("Interface")
    client = db.relationship("Client")

    __table_args__ = (db.UniqueConstraint("network_domain", "address", name="uq_ip_addresses_domain_address"),)

    def to_dict(self):
        return {
            "id": self.id, "address": self.address, "network_domain": self.network_domain, "subnet_id": self.subnet_id,
            "subnet": self.subnet.cidr if self.subnet else None, "status": self.status, "role": self.role,
            "equipment": {"id": self.equipment.id, "name": self.equipment.name} if self.equipment else None,
            "interface": {"id": self.interface.id, "name": self.interface.name} if self.interface else None,
            "client": {"id": self.client.id, "name": self.client.name} if self.client else None,
            "client_access_id": self.client_access_id, "connection_id": self.connection_id,
            "reservation_id": self.reservation_id, "dns_name": self.dns_name, "description": self.description,
            "updated_at": _iso(self.updated_at),
        }


# ---------------------------------------------------------------- VLANs

SCOPE_TYPES = ("SITE", "EQUIPMENT", "PE", "DOMAIN", "CUSTOM")
REUSE_POLICIES = ("EXCLUSIVE", "SHARED")  # EXCLUSIVE: one assignment per VLAN in the scope
VLAN_STATUSES = ("AVAILABLE", "RESERVED", "ASSIGNED", "OUT_OF_SERVICE", "NEEDS_VALIDATION")


class VlanScope(TimestampMixin, db.Model):
    """An allocation scope: VLAN IDs are unique inside a scope, and may be reused in other (isolated) scopes."""

    __tablename__ = "vlan_scopes"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True)
    scope_type = db.Column(db.Enum(*SCOPE_TYPES, name="vlan_scope_type"), nullable=False)
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="RESTRICT"), index=True)
    equipment_id = db.Column(db.Integer, db.ForeignKey("equipment.id", ondelete="RESTRICT"), index=True)
    network_domain = db.Column(db.String(64))
    reuse_policy = db.Column(db.Enum(*REUSE_POLICIES, name="vlan_reuse_policy"), nullable=False, default="EXCLUSIVE")
    description = db.Column(db.String(255))

    site = db.relationship("Site")
    equipment = db.relationship("Equipment")
    member_sites = db.relationship("Site", secondary="vlan_scope_sites", lazy="selectin")

    def to_dict(self, extra=None):
        d = {
            "id": self.id, "name": self.name, "scope_type": self.scope_type,
            "site": {"id": self.site.id, "code": self.site.code, "name": self.site.name} if self.site else None,
            "equipment": {"id": self.equipment.id, "name": self.equipment.name} if self.equipment else None,
            "network_domain": self.network_domain, "reuse_policy": self.reuse_policy, "description": self.description,
            "member_sites": [{"id": s.id, "code": s.code} for s in self.member_sites],
        }
        if extra:
            d.update(extra)
        return d


vlan_scope_sites = db.Table(
    "vlan_scope_sites",
    db.Column("scope_id", db.Integer, db.ForeignKey("vlan_scopes.id", ondelete="CASCADE"), primary_key=True),
    db.Column("site_id", db.Integer, db.ForeignKey("sites.id", ondelete="CASCADE"), primary_key=True),
)


class VlanPool(TimestampMixin, db.Model):
    __tablename__ = "vlan_pools"
    id = db.Column(db.Integer, primary_key=True)
    scope_id = db.Column(db.Integer, db.ForeignKey("vlan_scopes.id", ondelete="CASCADE"), nullable=False, index=True)
    name = db.Column(db.String(100), nullable=False)
    range_start = db.Column(db.SmallInteger, nullable=False)
    range_end = db.Column(db.SmallInteger, nullable=False)
    purpose = db.Column(db.String(100))

    __table_args__ = (db.CheckConstraint("range_start BETWEEN 1 AND 4094 AND range_end BETWEEN range_start AND 4094",
                                         name="range_ok"),)

    def to_dict(self):
        return {"id": self.id, "scope_id": self.scope_id, "name": self.name, "range_start": self.range_start,
                "range_end": self.range_end, "purpose": self.purpose}


class VlanInventory(TimestampMixin, db.Model):
    __tablename__ = "vlan_inventory"
    id = db.Column(db.Integer, primary_key=True)
    scope_id = db.Column(db.Integer, db.ForeignKey("vlan_scopes.id", ondelete="RESTRICT"), nullable=False, index=True)
    pool_id = db.Column(db.Integer, db.ForeignKey("vlan_pools.id", ondelete="SET NULL"), index=True)
    vlan_id = db.Column(db.SmallInteger, nullable=False)
    name = db.Column(db.String(100))
    status = db.Column(db.Enum(*VLAN_STATUSES, name="vlan_status"), nullable=False, default="AVAILABLE", index=True)
    held_by_reservation_id = db.Column(db.Integer, db.ForeignKey("reservations.id", ondelete="SET NULL",
                                                                 use_alter=True, name="fk_vlan_inventory_held_by"),
                                       unique=True)
    description = db.Column(db.String(255))
    row_version = db.Column(db.Integer, nullable=False, default=1)

    scope = db.relationship("VlanScope", lazy="joined", backref=db.backref("vlans", lazy="dynamic"))

    __mapper_args__ = {"version_id_col": row_version}
    __table_args__ = (
        db.UniqueConstraint("scope_id", "vlan_id", name="uq_vlan_inventory_scope_vlan"),
        db.CheckConstraint("vlan_id BETWEEN 1 AND 4094", name="vlan_range"),
    )

    def to_dict(self, extra=None):
        d = {"id": self.id, "scope_id": self.scope_id, "scope_name": self.scope.name, "pool_id": self.pool_id,
             "vlan_id": self.vlan_id, "name": self.name, "status": self.status,
             "held_by_reservation_id": self.held_by_reservation_id, "description": self.description,
             "row_version": self.row_version}
        if extra:
            d.update(extra)
        return d


class VlanAssignment(TimestampMixin, db.Model):
    """Client VLAN assignment — distinct from the VLAN inventory record itself."""

    __tablename__ = "vlan_assignments"
    id = db.Column(db.Integer, primary_key=True)
    vlan_inventory_id = db.Column(db.Integer, db.ForeignKey("vlan_inventory.id", ondelete="RESTRICT"), nullable=False, index=True)
    client_access_id = db.Column(db.Integer, db.ForeignKey("client_accesses.id", ondelete="CASCADE"), nullable=False, index=True)
    interface_id = db.Column(db.Integer, db.ForeignKey("interfaces.id", ondelete="SET NULL"), index=True)
    active = db.Column(db.Boolean, nullable=False, default=True)
    released_at = db.Column(db.DateTime)

    vlan = db.relationship("VlanInventory", lazy="joined")


class TopologyLayout(db.Model):
    """Saved node position for one topology view (view_key e.g. 'global', 'site:3')."""

    __tablename__ = "topology_layouts"
    id = db.Column(db.Integer, primary_key=True)
    view_key = db.Column(db.String(40), nullable=False)
    equipment_id = db.Column(db.Integer, db.ForeignKey("equipment.id", ondelete="CASCADE"), nullable=False)
    x = db.Column(db.Float, nullable=False)
    y = db.Column(db.Float, nullable=False)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (db.UniqueConstraint("view_key", "equipment_id", name="uq_topology_layouts_view_eq"),)
