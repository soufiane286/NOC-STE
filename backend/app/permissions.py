"""Single source of truth for role permissions, enforced by the API layer.

Two domains:
  * Infrastructure management  -> Administrator only
  * Client access management   -> all roles (approval rules arrive in Phase 3)
"""

ADMIN, MANAGER, USER = "ADMIN", "MANAGER", "USER"
ROLES = (ADMIN, MANAGER, USER)

PERMISSIONS = {
    # read access to everything infrastructure-related
    "infra.view": {ADMIN, MANAGER, USER},
    # every create/update/delete on sites, equipment, locations, racks, categories ...
    "infra.manage": {ADMIN},
    "infra.status": {ADMIN},
    "settings.manage": {ADMIN},
    "users.manage": {ADMIN},
    "audit.view_all": {ADMIN},
    "audit.view_team": {ADMIN, MANAGER},
    # network resources & topology (interfaces, connections, IPAM, VLAN inventory/scopes)
    "network.manage": {ADMIN},
    # client operations
    "client_access.create": {ADMIN, MANAGER, USER},      # submit requests / reservations
    "client_access.approve_user": {ADMIN, MANAGER},      # review submissions made by Users
    "client_access.approve_manager": {ADMIN},            # review submissions made by Managers
    "clients.manage": {ADMIN, MANAGER},                  # client directory & approved service records
    "client_access.direct": {ADMIN},                     # change official accesses without approval
    # operations
    "ops.create": {ADMIN, MANAGER, USER},                # open incidents, add comments
    "ops.manage": {ADMIN, MANAGER},                      # update/assign incidents, maintenance
    "reports.view": {ADMIN, MANAGER},
    "imports.manage": {ADMIN},
}


def has_permission(role_code: str, perm: str) -> bool:
    return role_code in PERMISSIONS.get(perm, set())


def permissions_for(role_code: str) -> list[str]:
    return sorted(p for p, roles in PERMISSIONS.items() if role_code in roles)
