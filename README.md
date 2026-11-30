# NOC-STE

Telecom and IT asset management with NOC-style dashboards. It covers infrastructure inventory, network resources (ports, IPAM, VLANs), client access operations with an approval workflow, a geographic map, interactive topology, legacy data import, incidents and maintenance, and reports.

React + TypeScript + Tailwind interface · Flask REST API · MySQL · Docker.

## Install (3 commands)

On a Linux server (Ubuntu, Debian, Raspberry Pi OS 64-bit, RHEL family) with internet access:

```bash
git clone https://github.com/<you>/noc-ste.git     # or: unzip noc-ste.zip
cd noc-ste
sudo ./noc-ste.sh install
```

The installer:
1. installs Docker if it is missing
2. generates a private `.env` with random database passwords, a secret key and the first Administrator password
3. builds the application and starts it
4. waits until it is healthy, then prints the address and the sign-in details

The first Administrator must choose a new password at first sign-in. To use a port other than 8080, run `sudo HTTP_PORT=80 ./noc-ste.sh install`.

Only two containers run: `app` (the web interface and API in one image) and `db` (MySQL 8.4). Data is kept in two Docker volumes (database and documents). The app restarts automatically after a reboot.

## Everyday commands

```bash
sudo ./noc-ste.sh status                  # containers, health, address
sudo ./noc-ste.sh start | stop | restart
sudo ./noc-ste.sh logs [-f]
sudo ./noc-ste.sh backup [folder]         # one .noc-ste file, default folder ./backups
sudo ./noc-ste.sh restore FILE.noc-ste    # replaces all data (asks you to type RESTORE)
sudo ./noc-ste.sh update                  # after unpacking a new version: backs up, rebuilds, migrates
sudo ./noc-ste.sh emergency-admin [HOURS] # break-glass Administrator (root only)
sudo ./noc-ste.sh emergency-admin off
sudo ./noc-ste.sh uninstall [--purge]     # --purge also deletes all data
```

**Raspberry Pi:** the installer uses 1 worker automatically on machines with less than 2 GB of RAM.

**Map tiles:** the map uses OpenStreetMap tiles, which are loaded by the user's browser. Browsers without internet access see markers and links on a blank background.

## One-file backup and restore

A `.noc-ste` file contains everything: all data, settings, user accounts (with hashed passwords), the audit log and attached documents.

- **Create one** under *Settings → Backup & restore → Download full backup*, or with `sudo ./noc-ste.sh backup`.
- **Restore** from the same screen (choose the file, type `RESTORE`) or with `sudo ./noc-ste.sh restore FILE`.
- **What restore does:**
  - replaces all data in a single database transaction
  - restores the documents
  - signs everyone out
- **What restore refuses:**
  - files that are not NOC-STE backups
  - backups made by a different database version of NOC-STE (restore on the same version, then update)

## Emergency Administrator (break-glass)

If no Administrator can sign in, someone with **root on the server** runs:

```bash
sudo ./noc-ste.sh emergency-admin        # valid 24 h (1–72 h allowed)
```

This creates or re-enables the account `emergency-admin` and prints a one-time password.
- **What it can do:** it has Administrator rights, including resetting the primary Administrator's password.
- **Limits:** it expires automatically. Every use is written to the audit log, and the primary Administrator is notified.
- **Who can create it:** it cannot be created or re-enabled from the web interface, only from the server. Administrators can disable it from User Management, or root can run `sudo ./noc-ste.sh emergency-admin off`.
- **Root only:** the command refuses to run for anyone except root. Note that anyone allowed to run Docker on the server effectively has root access too.

## Select all or some (bulk actions)

Tables with checkboxes support ticking individual rows, the whole page (header checkbox), or **every matching record** (the "Select all N matching" link that appears after ticking a full page).

| Where | Bulk actions |
|---|---|
| Equipment inventory | set operational status, delete |
| Sites | set operational status, delete |
| Interfaces (global list and per device) | set allocation (free / out of service / needs validation), admin up/down, operational status, delete |
| IP addresses (IPAM and subnet pages) | set status, delete |
| VLAN inventory | mark available / out of service / needs validation |
| Users | activate, disable |
| Approval Center | approve, reject (one reason for all) |

Each record goes through the same permission and integrity checks as when it is changed on its own. For example, held ports aren't changed, and a Manager's own submissions aren't approved by that Manager. Anything refused is skipped and reported, with the reason.

## How the application starts

On every start the app container:
1. waits for MySQL
2. applies migrations (`flask db upgrade`)
3. runs `flask bootstrap`, which is idempotent: it creates the 3 roles, the default equipment categories, and the primary Administrator (first start only)

No operational data is ever created automatically.

## Modules

| Section | What it does |
|---|---|
| NOC Dashboard | Live database counts, utilisation, alerts, approvals and activity. **Interactive:** click any tile, bar, status segment or legend row to open the matching filtered list; click a site's bar to focus the whole dashboard on that site (or pick one from the site selector); auto-refresh every 30 s / 1 min / 5 min. **Customisable:** press *Customise* to drag cards into a new order, set each card's width (S/M/L), hide or restore cards, and choose which key figures appear. Your layout is saved to your account, so it follows you to other browsers. |
| Infrastructure Map | Leaflet + OpenStreetMap. Marker colour = site status, marker size = site category, plus documented site links. Search and filters, a site panel linking to equipment and topology. The Administrator can place a site by clicking the map; coordinates are never guessed. |
| Network Topology | React Flow views: global, per site, per equipment (neighbourhood) and per client (traced path). Distinct nodes per category, link technology and interface labels, status colours. The Administrator can drag and save layouts, or drag between nodes to document a connection. Only database relationships are drawn. |
| Sites & Locations | Sites, rooms/data centers, racks with visual elevation, documented site-to-site links. A site can't be deleted while dependent records exist. |
| Vendors | Manufacturers, suppliers, integrators and service providers with website, account number, account manager, support phone/email/portal and escalation notes. Each vendor page lists its models and installed equipment with warranty and support-contract dates; support contracts ending within 90 days appear in the dashboard alerts. |
| Equipment Inventory | Full asset record (now including vendor support contract reference and end date) with tabs: Overview (rack placement), Interfaces & Ports, Connections & relationships, IP Addresses, VLANs, Connected Clients, Reservations, Documents, Maintenance History, Activity History. |
| Interfaces & Ports | Per-device port grid and table, bulk series generation, unique names per device. Allocation states are FREE / RESERVED / ASSIGNED / OUT OF SERVICE / NEEDS VALIDATION. RESERVED and ASSIGNED are set only by the workflow. Cabled uplink ports can't be given to clients. |
| IP Address Management | IPv4 and IPv6 subnets per network domain/VRF with automatic parent/child nesting; partial overlaps are rejected. Includes client pools, gateway, utilisation, a clickable address map for subnets up to /22, next-free suggestions, duplicate rejection, data-quality findings and per-address history. |
| VLAN Management | Allocation scopes (site, equipment, PE, shared domain, custom group) with an exclusive or shared reuse policy, pools/ranges and bulk status changes. VLAN IDs are unique only inside their scope. Client assignments are kept separate from the VLAN inventory. NEEDS_VALIDATION VLANs are never offered for allocation. |
| Clients & Services | Common client directory. PRI and VPLS data live in separate tables (`pri_records`, `vpls_records`); Ethernet access and other services are also supported. Access connections, change/termination requests, **Trace Client** (CLIENT → ACCESS PORT → ITN → AGG → PE → BACKBONE), reservation history. |
| Resource Reservations | 8-step guided workflow: site → equipment (chosen manually) → interface → VLAN scope → VLAN → client & service & IP → preview → submit. The User and Manager role see their own submissions; Managers and the Administrator see everything. |
| Approval Center | Queue of submissions you are allowed to review: approve, reject (reason required) or request a correction (the submitter edits and resubmits). |
| Incidents & Maintenance | Incidents with priority, assignment, comments, attachments and resolution. Maintenance scheduling with technician, outcome and history per device. |
| Legacy Data Transition | Excel (multiple worksheets), CSV and Grist CSV → staging → field mapping → validation → manual corrections → commit in one transaction → CSV report. |
| Reports & Analytics | 12 reports, filterable, with CSV and Excel export (including team activity). |
| User Management | Users, roles, temporary-password resets, unlocks, full audit log. |
| Settings | Equipment categories (with colours), backup and restore. |
| API & MCP access | Personal API tokens (read-only or read-write, optional expiry) and ready-to-paste setup for AI assistants. See below. |

Notifications (bell icon) go to: reviewers when a submission needs them; submitters on approval, rejection, correction request or expiry; technicians on assignment. Global search (Ctrl K) covers sites, equipment, hostnames, management IPs, serial numbers, interfaces, VLAN IDs, clients and ND/service references.

## AI assistants (MCP)

NOC-STE has a built-in **Model Context Protocol** server at `http://<server>:8080/mcp` (Streamable HTTP). Claude Code, Claude Desktop and other MCP clients can use it to look things up and, if you allow it, to act.

1. Open the user menu → **API & MCP access** → **New token**. Pick *read-only* (recommended) or *read-write* and an expiry. Copy the token (`nst_…`); it is shown once.
2. Add the server to your assistant, for example with Claude Code:
   ```bash
   claude mcp add --transport http noc-ste http://<server>:8080/mcp --header "Authorization: Bearer nst_..."
   ```
   The page shows snippets for Claude Desktop and generic JSON configs too.

**Tools.** Read: `search`, `get_dashboard`, `list_sites`, `get_site`, `list_equipment`, `get_equipment`, `list_interfaces`, `find_free_ports`, `list_connections`, `list_vlan_scopes`, `list_available_vlans`, `list_subnets`, `next_free_ips`, `list_clients`, `get_client`, `trace_client`, `list_reservations`, `get_reservation`, `list_incidents`, `list_vendors`, `get_vendor`, `run_report`. Write (read-write tokens only): `submit_client_access` (always goes through the normal approval workflow), `create_incident`, `add_incident_comment`, `set_equipment_status`.

**Safety.** Every tool call goes through the same REST API and role checks as the web UI, so a token can never do more than its owner. Read-only tokens are refused on every change. Tokens can't manage users, tokens, passwords, backups or imports. Revoke a token at any time from the same page; administrators can see and revoke everyone's tokens. Set `MCP_ENABLED=false` in `.env` to turn the endpoint off. Browser-origin requests are refused unless the origin is listed in `MCP_ALLOWED_ORIGINS` (comma-separated). The same tokens also work for plain REST scripts (`Authorization: Bearer nst_…`).

## Appearance

Click the palette icon in the top bar (also on the sign-in screen) to choose:
- **Colour theme:** Nebula (violet → cyan, default), Neon Ops (emerald → electric blue), Ocean (blue → teal), Sunset (orange → magenta) or Forest (green → lime).
- **Mode:** dark, light, or follow the system.
- **Ambient glow:** a soft colour wash behind pages, which you can turn on or off.

Choices are saved per browser. All colours come from CSS variables in `frontend/src/index.css`, so you can add a theme by copying one block and adding it to `THEMES` in `frontend/src/lib/theme.tsx`.

## Roles and permissions (enforced by the API)

| Operation | Admin | Manager | User |
|---|---|---|---|
| View infrastructure, topology, map, port/VLAN/IP availability | ✓ | ✓ | ✓ |
| Sites, equipment, interfaces, topology, IP pools, VLAN inventory & scopes, settings | ✓ | – | – |
| Create client access request / reservation, edit own pending ones | ✓ | ✓ | ✓ |
| Change or termination request on an existing access | ✓ (applied immediately) | ✓ | ✓ |
| Approve User submissions | ✓ | ✓ | – |
| Approve Manager submissions | ✓ | – | – |
| Approve own submissions | – | – | – |
| Manage client directory and approved service records | ✓ | ✓ | – |
| Open incidents, comment | ✓ | ✓ | ✓ |
| Update/assign incidents, schedule maintenance | ✓ | ✓ | – |
| Reports, team activity | ✓ | ✓ | – |
| Legacy import, users, full audit log | ✓ | – | – |

`backend/app/permissions.py` is the single source of truth for these rules. The Administrator role belongs to the primary account (which cannot be demoted or disabled) and, temporarily, to the server-created emergency account. When the Administrator submits a request, it is either assigned immediately or held as RESERVED and activated later.

## Resource allocation guarantees

- **Holding resources.** A submission validates and holds its port, VLAN and IP inside one transaction. The rows are locked (`SELECT … FOR UPDATE`) before anything is written.
- **Database-level protection against double booking:**
  - `interfaces.held_by_reservation_id` and `vlan_inventory.held_by_reservation_id` are UNIQUE.
  - `(network_domain, address)` is UNIQUE in `ip_addresses`.
  - A race test with 10 parallel submissions for the same port always produces exactly one success. The other submitters get a clear 422 response saying the port is reserved.
- **Who can submit what:**
  - A port is only offered if it is FREE (or explicitly shared).
  - Ports that are uplinks or marked NEEDS_VALIDATION are refused.
  - A VLAN must be AVAILABLE in an exclusive scope.
  - A scope must apply to the chosen device: its own scope, its site's scope, a domain/custom scope that includes its site, or the scope of a PE it is connected to through documented links.
- **Reviewing:**
  - The reservation row is locked while a decision is made, so the first authorised decision wins and later attempts get 409.
  - Approving converts the holds into the official client access (port ASSIGNED, VLAN ASSIGNED with a `vlan_assignments` row, IP ASSIGNED).
  - Rejection, cancellation and expiry release everything the reservation held.
- **Holds expire** after `RESERVATION_HOLD_DAYS` (default 7).
- **Change requests** keep the official access unchanged until approval. Previous and proposed values are both recorded.
- **Full history** is kept in `reservation_events` (submission and approval history) and `audit_logs`.

## Legacy data rules

- The legacy files are optional. The application works with no import, and Grist is never a runtime dependency.
- Original values stay untouched in staging (`raw`). Corrections are stored separately (`overrides`). The source file, sheet and row are kept for every record.
- **What validation finds:**
  - duplicates in the database and inside the file
  - missing or ambiguous references
  - invalid IPs, MACs and CIDRs
  - inconsistent equipment names (spacing/case)
  - missing site associations
  - ambiguous interfaces
  - VLAN conflicts within a scope
- **Imported ports and VLANs** become **NEEDS_VALIDATION**. They are never marked available just because no client is recorded against them; only an explicit OUT_OF_SERVICE in the source is kept.
- **Commits** are all-or-nothing. Rows with errors or duplicates stay in staging until they are fixed or skipped.
- **Recommended order:** sites → equipment → interfaces → subnets → IP addresses → VLAN inventory → clients → services.
- **Converters** for specific legacy spreadsheets live in `tools/legacy-import/` (for example the AGG_CASA workbook). Spreadsheets are git-ignored because they contain customer data.

## Monitoring readiness

Sites, equipment, interfaces and connections each carry `status`, `status_source` (MANUAL / AUTOMATIC), `status_updated_at` and `status_note`. Today every status is set manually and shown with a "MAN" tag. A future poller (ICMP/SNMP) can write AUTOMATIC statuses into the same columns, and add history tables, without changing the existing schema or UI.

## Database

There are 38 tables, managed with Alembic migrations in `backend/migrations`:

- **Identity:** `users`, `roles`, `user_sessions`, `notifications`, `audit_logs`
- **Infrastructure:** `sites`, `site_links`, `locations` (rooms / data centers), `racks`, `equipment`, `equipment_types`, `manufacturers`, `documents`, `interfaces`, `connections`, `equipment_relationships`, `topology_layouts`
- **Network resources:** `subnets`, `ip_addresses`, `vlan_scopes`, `vlan_scope_sites`, `vlan_pools`, `vlan_inventory`, `vlan_assignments`
- **Client operations:** `clients`, `services`, `pri_records`, `vpls_records`, `client_accesses` (official assignments), `reservations` (submissions, including change requests), `reservation_events` (submission and approval history)
- **Operations:** `incidents`, `incident_comments`, `maintenance_records`
- **Legacy:** `import_batches`, `import_staging_records`, `import_field_mappings`, `import_errors`

Permissions are defined in code (`permissions.py`) rather than in a table, so they can't drift from the API checks.

## Development

```bash
# backend (MySQL or MariaDB)
cd backend && pip install -r requirements.txt
export DATABASE_URL="mysql+pymysql://nocste:nocste@localhost:3306/nocste?charset=utf8mb4" FLASK_APP=wsgi.py
flask db upgrade && ADMIN_PASSWORD='Initial-Pass1!' flask bootstrap && flask run -p 5000

# frontend (proxies /api to :5000)
cd frontend && npm install && npm run dev
```

**Tests:** `cd backend && python -m pytest -q` runs 45 tests against a real MySQL database (default `nocste_test`; override with `TEST_DATABASE_URL`). They cover permissions, the workflow, concurrency rules, IPAM, VLAN scopes, imports, reports, topology/trace, bulk actions, emergency access, backup/restore, vendors, API tokens, the MCP server and dashboard preferences.

**Never point the tests at production:** they drop and recreate every table in the database they use.

**Continuous integration (GitHub Actions).** Every push and pull request runs `.github/workflows/ci.yml`:

| Job | What it proves |
|---|---|
| Backend tests | Migrations build the schema from scratch on MySQL 8.4 and match the models; the 45 tests pass on MySQL 8.4 (strict SQL mode). |
| Frontend | `npm ci`, ESLint (including the React hooks rules), TypeScript type-check and production build. |
| Real install | Runs `sudo ./noc-ste.sh install` on a clean Ubuntu runner, signs in, changes the first password, loads the dashboard, checks the MCP endpoint refuses anonymous calls, then does a backup → restore round trip. |

Open the **Actions** tab on GitHub to see the results. You can also start a run by hand with **Run workflow**.

**Schema changes:** run `flask db migrate -m "…"`, then review the generated migration before committing it.

## Project layout

```
backend/app/
  models/       identity, infrastructure, network, clients, operations (incl. import staging)
  api/          auth, users, sites, catalog, equipment, network, ipam, vlans, clients, reservations,
                notifications, topology, operations, reports, imports, dashboard
  graph.py      path finding over documented connections (trace, PE scope resolution)
  permissions.py
backend/migrations/   Alembic
backend/tests/        pytest (MySQL)
frontend/src/pages/   one file per module
frontend/src/components/  layout (sidebar, search, notifications), UI kit, generic form modal
noc-ste.sh            install & management script
.github/workflows/    CI: tests, lint/build, real Docker install
tools/legacy-import/  converters for legacy spreadsheets
Dockerfile            single application image (interface + API)
```
