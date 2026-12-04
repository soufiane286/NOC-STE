"""Phase 3 — client operations: clients, services (PRI/VPLS kept separate), accesses, reservations & approvals."""
from ..extensions import db
from .base import TimestampMixin, utcnow
from .identity import _iso


class Client(TimestampMixin, db.Model):
    __tablename__ = "clients"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(160), nullable=False, index=True)
    reference = db.Column(db.String(64), nullable=False, unique=True)
    address = db.Column(db.String(255))
    contact_name = db.Column(db.String(128))
    contact_phone = db.Column(db.String(40))
    contact_email = db.Column(db.String(255))
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="SET NULL"), index=True)
    technical_description = db.Column(db.Text)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    row_version = db.Column(db.Integer, nullable=False, default=1)

    site = db.relationship("Site")
    __mapper_args__ = {"version_id_col": row_version}

    def to_dict(self, extra=None):
        d = {"id": self.id, "name": self.name, "reference": self.reference, "address": self.address,
             "contact_name": self.contact_name, "contact_phone": self.contact_phone, "contact_email": self.contact_email,
             "site": {"id": self.site.id, "code": self.site.code, "name": self.site.name} if self.site else None,
             "technical_description": self.technical_description, "row_version": self.row_version,
             "created_at": _iso(self.created_at), "updated_at": _iso(self.updated_at)}
        if extra:
            d.update(extra)
        return d


SERVICE_TYPES = ("PRI", "VPLS", "ETHERNET_ACCESS", "OTHER")
SERVICE_STATUSES = ("PENDING", "ACTIVE", "SUSPENDED", "TERMINATED")


class Service(TimestampMixin, db.Model):
    """Common service header; type-specific data lives in pri_records / vpls_records."""

    __tablename__ = "services"
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id", ondelete="RESTRICT"), nullable=False, index=True)
    service_type = db.Column(db.Enum(*SERVICE_TYPES, name="service_type"), nullable=False, index=True)
    reference = db.Column(db.String(64), nullable=False, unique=True)  # ND / service reference
    name = db.Column(db.String(160))
    bandwidth_mbps = db.Column(db.Integer)
    status = db.Column(db.Enum(*SERVICE_STATUSES, name="service_status"), nullable=False, default="PENDING", index=True)
    activation_date = db.Column(db.Date)
    termination_date = db.Column(db.Date)
    description = db.Column(db.Text)

    client = db.relationship("Client", backref=db.backref("services", lazy="dynamic"))
    pri = db.relationship("PriRecord", uselist=False, back_populates="service", cascade="all, delete-orphan")
    vpls = db.relationship("VplsRecord", uselist=False, back_populates="service", cascade="all, delete-orphan")

    def to_dict(self):
        return {
            "id": self.id, "client": {"id": self.client.id, "name": self.client.name, "reference": self.client.reference},
            "service_type": self.service_type, "reference": self.reference, "name": self.name,
            "bandwidth_mbps": self.bandwidth_mbps, "status": self.status,
            "activation_date": self.activation_date.isoformat() if self.activation_date else None,
            "termination_date": self.termination_date.isoformat() if self.termination_date else None,
            "description": self.description,
            "pri": self.pri.to_dict() if self.pri else None,
            "vpls": self.vpls.to_dict() if self.vpls else None,
        }


class PriRecord(db.Model):
    __tablename__ = "pri_records"
    id = db.Column(db.Integer, primary_key=True)
    service_id = db.Column(db.Integer, db.ForeignKey("services.id", ondelete="CASCADE"), nullable=False, unique=True)
    number_range = db.Column(db.String(100))
    pilot_number = db.Column(db.String(40))
    channels = db.Column(db.SmallInteger)
    signaling = db.Column(db.String(40))  # e.g. ISDN-PRI Q.931, CAS
    switch_name = db.Column(db.String(100))
    e1_count = db.Column(db.SmallInteger)
    notes = db.Column(db.String(255))
    service = db.relationship("Service", back_populates="pri")

    FIELDS = ("number_range", "pilot_number", "channels", "signaling", "switch_name", "e1_count", "notes")

    def to_dict(self):
        return {f: getattr(self, f) for f in self.FIELDS}


class VplsRecord(db.Model):
    __tablename__ = "vpls_records"
    id = db.Column(db.Integer, primary_key=True)
    service_id = db.Column(db.Integer, db.ForeignKey("services.id", ondelete="CASCADE"), nullable=False, unique=True)
    vpls_name = db.Column(db.String(100))
    vpls_id = db.Column(db.String(40))  # VC ID / VSI ID
    route_distinguisher = db.Column(db.String(40))
    route_target = db.Column(db.String(100))
    topology = db.Column(db.String(30))  # FULL_MESH, HUB_SPOKE
    mtu = db.Column(db.SmallInteger)
    notes = db.Column(db.String(255))
    service = db.relationship("Service", back_populates="vpls")

    FIELDS = ("vpls_name", "vpls_id", "route_distinguisher", "route_target", "topology", "mtu", "notes")

    def to_dict(self):
        return {f: getattr(self, f) for f in self.FIELDS}


ACCESS_STATUSES = ("ACTIVE", "SUSPENDED", "TERMINATED")


class ClientAccess(TimestampMixin, db.Model):
    """The official assignment of network resources to a client service."""

    __tablename__ = "client_accesses"
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id", ondelete="RESTRICT"), nullable=False, index=True)
    service_id = db.Column(db.Integer, db.ForeignKey("services.id", ondelete="SET NULL"), index=True)
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="RESTRICT"), nullable=False, index=True)
    equipment_id = db.Column(db.Integer, db.ForeignKey("equipment.id", ondelete="RESTRICT"), nullable=False, index=True)
    interface_id = db.Column(db.Integer, db.ForeignKey("interfaces.id", ondelete="RESTRICT"), index=True)
    vlan_inventory_id = db.Column(db.Integer, db.ForeignKey("vlan_inventory.id", ondelete="RESTRICT"), index=True)
    bandwidth_mbps = db.Column(db.Integer)
    status = db.Column(db.Enum(*ACCESS_STATUSES, name="access_status"), nullable=False, default="ACTIVE", index=True)
    description = db.Column(db.Text)
    activated_at = db.Column(db.DateTime, default=utcnow)
    terminated_at = db.Column(db.DateTime)
    source_reservation_id = db.Column(db.Integer, db.ForeignKey("reservations.id", ondelete="SET NULL",
                                                                use_alter=True, name="fk_client_accesses_source"))
    row_version = db.Column(db.Integer, nullable=False, default=1)

    client = db.relationship("Client", backref=db.backref("accesses", lazy="dynamic"))
    service = db.relationship("Service")
    site = db.relationship("Site")
    equipment = db.relationship("Equipment")
    interface = db.relationship("Interface")
    vlan = db.relationship("VlanInventory")

    __mapper_args__ = {"version_id_col": row_version}

    def to_dict(self):
        from .network import IPAddress

        ips = IPAddress.query.filter_by(client_access_id=self.id).all()
        return {
            "id": self.id,
            "client": {"id": self.client.id, "name": self.client.name, "reference": self.client.reference},
            "service": {"id": self.service.id, "reference": self.service.reference, "service_type": self.service.service_type} if self.service else None,
            "site": {"id": self.site.id, "code": self.site.code, "name": self.site.name},
            "equipment": {"id": self.equipment.id, "name": self.equipment.name, "type": self.equipment.equipment_type.code},
            "interface": {"id": self.interface.id, "name": self.interface.name} if self.interface else None,
            "vlan": {"id": self.vlan.id, "vlan_id": self.vlan.vlan_id, "scope": self.vlan.scope.name} if self.vlan else None,
            "ip_addresses": [{"id": i.id, "address": i.address, "subnet": i.subnet.cidr if i.subnet else None} for i in ips],
            "bandwidth_mbps": self.bandwidth_mbps, "status": self.status, "description": self.description,
            "activated_at": _iso(self.activated_at), "terminated_at": _iso(self.terminated_at),
            "row_version": self.row_version,
        }


RESERVATION_KINDS = ("NEW_ACCESS", "CHANGE", "TERMINATION")
RESERVATION_STATUSES = ("PENDING_APPROVAL", "CORRECTION_REQUESTED", "RESERVED", "ASSIGNED", "REJECTED",
                        "CANCELLED", "EXPIRED", "RELEASED")
OPEN_STATUSES = ("PENDING_APPROVAL", "CORRECTION_REQUESTED", "RESERVED")


class Reservation(TimestampMixin, db.Model):
    """A client-access submission (new access or change request) and the resources it temporarily holds."""

    __tablename__ = "reservations"
    id = db.Column(db.Integer, primary_key=True)
    reference = db.Column(db.String(24), nullable=False, unique=True)
    kind = db.Column(db.Enum(*RESERVATION_KINDS, name="reservation_kind"), nullable=False, default="NEW_ACCESS")
    status = db.Column(db.Enum(*RESERVATION_STATUSES, name="reservation_status"), nullable=False, index=True)

    client_id = db.Column(db.Integer, db.ForeignKey("clients.id", ondelete="RESTRICT"), index=True)
    new_client = db.Column(db.JSON)  # proposed client when not yet in the directory
    service_id = db.Column(db.Integer, db.ForeignKey("services.id", ondelete="SET NULL"), index=True)
    service_type = db.Column(db.Enum(*SERVICE_TYPES, name="service_type"), nullable=False)
    service_reference = db.Column(db.String(64))
    target_access_id = db.Column(db.Integer, db.ForeignKey("client_accesses.id", ondelete="SET NULL"), index=True)

    site_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="RESTRICT"), index=True)
    equipment_id = db.Column(db.Integer, db.ForeignKey("equipment.id", ondelete="RESTRICT"), index=True)
    interface_id = db.Column(db.Integer, db.ForeignKey("interfaces.id", ondelete="RESTRICT"), index=True)
    vlan_scope_id = db.Column(db.Integer, db.ForeignKey("vlan_scopes.id", ondelete="RESTRICT"))
    vlan_inventory_id = db.Column(db.Integer, db.ForeignKey("vlan_inventory.id", ondelete="RESTRICT"), index=True)
    ip_subnet_id = db.Column(db.Integer, db.ForeignKey("subnets.id", ondelete="SET NULL"))
    ip_address = db.Column(db.String(45))
    bandwidth_mbps = db.Column(db.Integer)
    description = db.Column(db.Text)
    previous_values = db.Column(db.JSON)
    proposed_values = db.Column(db.JSON)

    submitted_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    submitter_role = db.Column(db.String(20), nullable=False)
    submitted_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    expires_at = db.Column(db.DateTime, index=True)
    reviewer_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at = db.Column(db.DateTime)
    decision_note = db.Column(db.Text)
    client_access_id = db.Column(db.Integer, db.ForeignKey("client_accesses.id", ondelete="SET NULL"))
    notes = db.Column(db.Text)
    row_version = db.Column(db.Integer, nullable=False, default=1)

    client = db.relationship("Client", foreign_keys=[client_id])
    service = db.relationship("Service", foreign_keys=[service_id])
    site = db.relationship("Site")
    equipment = db.relationship("Equipment")
    interface = db.relationship("Interface", foreign_keys=[interface_id])
    vlan_scope = db.relationship("VlanScope")
    vlan = db.relationship("VlanInventory", foreign_keys=[vlan_inventory_id])
    subnet = db.relationship("Subnet")
    submitted_by = db.relationship("User", foreign_keys=[submitted_by_id], lazy="joined")
    reviewer = db.relationship("User", foreign_keys=[reviewer_id], lazy="joined")
    target_access = db.relationship("ClientAccess", foreign_keys=[target_access_id])

    __mapper_args__ = {"version_id_col": row_version}

    @property
    def client_label(self):
        if self.client:
            return f"{self.client.name} ({self.client.reference})"
        if self.new_client:
            return f"{self.new_client.get('name')} ({self.new_client.get('reference')}) — new"
        return None

    def to_dict(self, history=False):
        d = {
            "id": self.id, "reference": self.reference, "kind": self.kind, "status": self.status,
            "client": {"id": self.client.id, "name": self.client.name, "reference": self.client.reference} if self.client else None,
            "new_client": self.new_client, "client_label": self.client_label,
            "service_type": self.service_type, "service_reference": self.service_reference,
            "service": {"id": self.service.id, "reference": self.service.reference} if self.service else None,
            "target_access_id": self.target_access_id,
            "site": {"id": self.site.id, "code": self.site.code, "name": self.site.name} if self.site else None,
            "equipment": {"id": self.equipment.id, "name": self.equipment.name, "type": self.equipment.equipment_type.code} if self.equipment else None,
            "interface": {"id": self.interface.id, "name": self.interface.name} if self.interface else None,
            "vlan_scope": {"id": self.vlan_scope.id, "name": self.vlan_scope.name} if self.vlan_scope else None,
            "vlan": {"id": self.vlan.id, "vlan_id": self.vlan.vlan_id} if self.vlan else None,
            "ip_subnet": {"id": self.subnet.id, "cidr": self.subnet.cidr} if self.subnet else None,
            "ip_address": self.ip_address, "bandwidth_mbps": self.bandwidth_mbps, "description": self.description,
            "previous_values": self.previous_values, "proposed_values": self.proposed_values,
            "submitted_by": {"id": self.submitted_by.id, "username": self.submitted_by.username,
                             "full_name": self.submitted_by.full_name},
            "submitter_role": self.submitter_role, "submitted_at": _iso(self.submitted_at),
            "expires_at": _iso(self.expires_at),
            "reviewer": {"id": self.reviewer.id, "username": self.reviewer.username} if self.reviewer else None,
            "reviewed_at": _iso(self.reviewed_at), "decision_note": self.decision_note,
            "client_access_id": self.client_access_id, "notes": self.notes, "row_version": self.row_version,
        }
        if history:
            d["history"] = [e.to_dict() for e in
                            ReservationEvent.query.filter_by(reservation_id=self.id).order_by(ReservationEvent.id)]
        return d


class ReservationEvent(db.Model):
    """Submission & approval history (who did what, with a snapshot of the values at that time)."""

    __tablename__ = "reservation_events"
    id = db.Column(db.Integer, primary_key=True)
    reservation_id = db.Column(db.Integer, db.ForeignKey("reservations.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    username = db.Column(db.String(64))
    action = db.Column(db.String(30), nullable=False)  # SUBMITTED, EDITED, APPROVED, REJECTED, CORRECTION_REQUESTED...
    from_status = db.Column(db.String(30))
    to_status = db.Column(db.String(30))
    note = db.Column(db.Text)
    snapshot = db.Column(db.JSON)

    def to_dict(self):
        return {"id": self.id, "created_at": _iso(self.created_at), "username": self.username, "action": self.action,
                "from_status": self.from_status, "to_status": self.to_status, "note": self.note,
                "snapshot": self.snapshot}
