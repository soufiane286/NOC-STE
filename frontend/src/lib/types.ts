export type Role = "ADMIN" | "MANAGER" | "USER";
export type OpStatus = "OPERATIONAL" | "DEGRADED" | "DOWN" | "MAINTENANCE" | "UNKNOWN";
export const OP_STATUSES: OpStatus[] = ["OPERATIONAL", "DEGRADED", "DOWN", "MAINTENANCE", "UNKNOWN"];

export const SITE_CATEGORIES = [
  "CORE", "POP", "DATA_CENTER", "CENTRAL_OFFICE", "AGGREGATION", "ACCESS", "RADIO_SITE", "CUSTOMER", "OFFICE", "OTHER",
] as const;
export const LOCATION_KINDS = ["DATA_CENTER", "EQUIPMENT_ROOM", "SHELTER", "CABINET_AREA", "OTHER"] as const;
export const LINK_TYPES = ["FIBER", "MICROWAVE", "COPPER", "LEASED_LINE", "SATELLITE", "LOGICAL", "OTHER"] as const;

export interface User {
  id: number;
  username: string;
  email: string | null;
  full_name: string;
  role: Role;
  is_active: boolean;
  is_primary_admin: boolean;
  is_emergency?: boolean;
  emergency_expires_at?: string | null;
  must_change_password: boolean;
  locked: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface StatusFields {
  status: OpStatus;
  status_source: "MANUAL" | "AUTOMATIC";
  status_updated_at: string | null;
  status_note: string | null;
}

export interface Site extends StatusFields {
  id: number;
  name: string;
  code: string;
  city: string | null;
  region: string | null;
  address: string | null;
  latitude: number | null;
  longitude: number | null;
  category: string;
  description: string | null;
  row_version: number;
  equipment_count?: number;
  created_at: string;
  updated_at: string;
}

export interface Rack {
  id: number;
  location_id: number;
  location_name: string;
  site_id: number;
  name: string;
  height_u: number;
  width_mm: number | null;
  depth_mm: number | null;
  description: string | null;
}

export interface Location {
  id: number;
  site_id: number;
  name: string;
  kind: string;
  floor: string | null;
  description: string | null;
  racks?: Rack[];
}

export interface SiteLink {
  id: number;
  other_site: { id: number; name: string; code: string } | null;
  link_type: string;
  description: string | null;
}

export interface SiteDetail extends Site {
  equipment_by_type: { code: string; name: string; count: number }[];
  locations: Location[];
  links: SiteLink[];
}

export interface EquipmentType {
  id: number;
  code: string;
  name: string;
  domain: "TELECOM" | "IT";
  description: string | null;
  color: string | null;
  sort_order: number;
  is_system: boolean;
}

export interface Manufacturer { id: number; name: string; website: string | null }

export interface Equipment extends StatusFields {
  id: number;
  name: string;
  hostname: string | null;
  asset_ref: string | null;
  equipment_type: { id: number; code: string; name: string; color: string | null };
  manufacturer: { id: number; name: string } | null;
  model: string | null;
  serial_number: string | null;
  hardware_version: string | null;
  software_version: string | null;
  management_ip: string | null;
  mac_address: string | null;
  site: { id: number; name: string; code: string };
  location: { id: number; name: string } | null;
  rack: { id: number; name: string; height_u: number } | null;
  rack_position: number | null;
  rack_units: number;
  installation_date: string | null;
  warranty_expiration: string | null;
  support_contract_ref?: string | null;
  support_expiration?: string | null;
  description: string | null;
  row_version: number;
  created_at: string;
  updated_at: string;
  documents?: DocumentRec[];
}

export interface DocumentRec {
  id: number;
  original_name: string;
  content_type: string | null;
  size_bytes: number;
  description: string | null;
  uploaded_by: string | null;
  uploaded_at: string;
}

export interface AuditEntry {
  id: number;
  created_at: string;
  user_id: number | null;
  username: string | null;
  action: string;
  entity_type: string;
  entity_id: number | null;
  entity_label: string | null;
  changes: Record<string, unknown> | null;
}

export interface Page<T> { items: T[]; page: number; per_page: number; total: number; pages: number }

// ---------------------------------------------------------------- phases 2–6
export const INTERFACE_TYPES = ["ETHERNET", "FAST_ETHERNET", "GIGABIT_ETHERNET", "TEN_GIGABIT_ETHERNET", "FIBER", "SFP", "SFP_PLUS", "E1", "TDM", "SERIAL", "LOGICAL", "OTHER"];
export const ALLOCATION_STATUSES = ["FREE", "RESERVED", "ASSIGNED", "OUT_OF_SERVICE", "NEEDS_VALIDATION"] as const;
export type Allocation = (typeof ALLOCATION_STATUSES)[number];
export const LINK_TECHNOLOGIES = ["ETHERNET", "FIBER", "E1", "SERIAL", "MICROWAVE", "COPPER", "MPLS", "OTHER"];
export const RELATIONSHIP_TYPES = ["UPLINK", "BACKUP_UPLINK", "MEMBER_OF", "PEER", "MANAGED_BY", "OTHER"];
export const VLAN_STATUSES = ["AVAILABLE", "RESERVED", "ASSIGNED", "OUT_OF_SERVICE", "NEEDS_VALIDATION"];
export const SCOPE_TYPES = ["SITE", "EQUIPMENT", "PE", "DOMAIN", "CUSTOM"];
export const SERVICE_TYPES = ["PRI", "VPLS", "ETHERNET_ACCESS", "OTHER"];
export const SERVICE_STATUSES = ["PENDING", "ACTIVE", "SUSPENDED", "TERMINATED"];
export const RES_STATUSES = ["PENDING_APPROVAL", "CORRECTION_REQUESTED", "RESERVED", "ASSIGNED", "REJECTED", "CANCELLED", "EXPIRED", "RELEASED"];

type Ref = { id: number; name: string };
export interface Iface extends StatusFields {
  id: number; equipment: { id: number; name: string; site_id: number; type: string }; name: string; if_type: string;
  speed_mbps: number | null; mac_address: string | null; admin_status: "UP" | "DOWN"; allocation_status: Allocation;
  is_shared: boolean; held_by_reservation_id: number | null; description: string | null; row_version: number;
  connections?: { id: number; kind: string; technology: string; equipment: Ref; interface: Ref | null }[];
  client?: { id: number; name: string; access_id: number } | null;
}
export interface Conn extends StatusFields {
  id: number; kind: string; technology: string; bandwidth_mbps: number | null; description: string | null;
  a: { equipment: Ref & { type: string; site_id: number }; interface: Ref | null };
  b: { equipment: Ref & { type: string; site_id: number }; interface: Ref | null };
}
export interface Subnet {
  id: number; cidr: string; version: number; network_domain: string; name: string | null; purpose: string | null;
  is_pool: boolean; gateway: string | null; site: { id: number; code: string } | null; parent_id: number | null;
  description: string | null; size?: number | null; size_label?: string; used?: number; free?: number | null; utilisation?: number;
}
export interface IP {
  id: number; address: string; network_domain: string; subnet_id: number | null; subnet: string | null; status: string;
  role: string | null; equipment: Ref | null; interface: Ref | null; client: Ref | null; client_access_id: number | null;
  reservation_id: number | null; dns_name: string | null; description: string | null;
}
export interface Scope {
  id: number; name: string; scope_type: string; site: { id: number; code: string; name: string } | null;
  equipment: Ref | null; network_domain: string | null; reuse_policy: "EXCLUSIVE" | "SHARED"; description: string | null;
  member_sites: { id: number; code: string }[]; counts?: Record<string, number>;
  pools?: { id: number; name: string; range_start: number; range_end: number; purpose: string | null }[]; reason?: string;
}
export interface Vlan {
  id: number; scope_id: number; scope_name: string; pool_id: number | null; vlan_id: number; name: string | null;
  status: string; held_by_reservation_id: number | null; description: string | null; row_version: number;
  clients?: { client_id: number; client: string; access_id: number }[];
}
export interface Client {
  id: number; name: string; reference: string; address: string | null; contact_name: string | null;
  contact_phone: string | null; contact_email: string | null; site: { id: number; code: string; name: string } | null;
  technical_description: string | null; row_version: number; service_count?: number; active_accesses?: number;
}
export interface Service {
  id: number; client: { id: number; name: string; reference: string }; service_type: string; reference: string;
  name: string | null; bandwidth_mbps: number | null; status: string; activation_date: string | null;
  termination_date: string | null; description: string | null;
  pri: Record<string, string | number | null> | null; vpls: Record<string, string | number | null> | null;
}
export interface Access {
  id: number; client: { id: number; name: string; reference: string };
  service: { id: number; reference: string; service_type: string } | null; site: { id: number; code: string; name: string };
  equipment: Ref & { type: string }; interface: Ref | null; vlan: { id: number; vlan_id: number; scope: string } | null;
  ip_addresses: { id: number; address: string; subnet: string | null }[]; bandwidth_mbps: number | null; status: string;
  description: string | null; activated_at: string | null; terminated_at: string | null;
}
export interface Reservation {
  id: number; reference: string; kind: string; status: string; client: { id: number; name: string; reference: string } | null;
  new_client: Record<string, string> | null; client_label: string | null; service_type: string; service_reference: string | null;
  service: { id: number; reference: string } | null; target_access_id: number | null;
  site: { id: number; code: string; name: string } | null; equipment: (Ref & { type: string }) | null; interface: Ref | null;
  vlan_scope: Ref | null; vlan: { id: number; vlan_id: number } | null; ip_subnet: { id: number; cidr: string } | null;
  ip_address: string | null; bandwidth_mbps: number | null; description: string | null;
  previous_values: Record<string, unknown> | null; proposed_values: Record<string, unknown> | null;
  submitted_by: { id: number; username: string; full_name: string }; submitter_role: string; submitted_at: string;
  expires_at: string | null; reviewer: { id: number; username: string } | null; reviewed_at: string | null;
  decision_note: string | null; client_access_id: number | null; notes: string | null; row_version: number;
  history?: { id: number; created_at: string; username: string; action: string; from_status: string | null; to_status: string | null; note: string | null; snapshot: Record<string, unknown> | null }[];
  can_review?: boolean; can_edit?: boolean; can_cancel?: boolean; can_activate?: boolean;
}
export interface Incident {
  id: number; reference: string; title: string; description: string | null; priority: string; status: string;
  site: { id: number; code: string } | null; equipment: Ref | null; client: Ref | null;
  assigned_to: { id: number; full_name: string } | null; opened_by: string | null; opened_at: string;
  resolved_at: string | null; resolution: string | null; updated_at: string;
  comments?: { id: number; username: string; body: string; created_at: string }[]; documents?: DocumentRec[];
}
export interface Maintenance {
  id: number; title: string; kind: string; status: string; site: { id: number; code: string } | null; equipment: Ref | null;
  incident_id: number | null; technician: { id: number; full_name: string } | null; technician_name: string | null;
  scheduled_start: string | null; scheduled_end: string | null; completed_at: string | null; description: string | null; outcome: string | null;
}
