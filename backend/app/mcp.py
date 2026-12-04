"""MCP (Model Context Protocol) server for NOC-STE — Streamable HTTP transport, JSON-RPC 2.0, stateless.

Clients authenticate with a personal API token:  Authorization: Bearer nst_...
Every tool is executed as an internal call to the REST API with that same token, so the user's role,
the read-only flag of the token and all integrity rules apply exactly as in the web interface.
"""
import json

from flask import Blueprint, Response, current_app, jsonify, request

from .auth import TOKEN_PREFIX, load_api_token
from .backup import APP_NAME

bp = Blueprint("mcp", __name__)

SUPPORTED_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_TEXT = 60_000

INSTRUCTIONS = (
    "NOC-STE is a telecom & IT infrastructure manager: sites, equipment (PE, AGG, ITN, RAX, ...), interfaces/ports, "
    "IP subnets, VLAN scopes, clients, client access reservations with approvals, incidents and reports. "
    "Use `search` first when you only have a name, hostname, IP, VLAN ID or service reference. Port and VLAN "
    "availability must come from the tools — never assume a resource is free. Writing tools submit requests that may "
    "need approval; tell the user what was submitted and its status."
)


def _obj(props, required=()):
    return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}


S, I, B = {"type": "string"}, {"type": "integer"}, {"type": "boolean"}
STATUS = {"type": "string", "enum": ["OPERATIONAL", "DEGRADED", "DOWN", "MAINTENANCE", "UNKNOWN"]}

# name -> (description, input schema, read_only, handler(args) -> (method, path, params, body))
TOOLS = {
    "search": ("Search sites, equipment, hostnames, management IPs, serials, interfaces, VLAN IDs, clients and service/ND references.",
               _obj({"query": S}, ["query"]), True, lambda a: ("GET", "/api/search", {"q": a["query"]}, None)),
    "get_dashboard": ("NOC overview: counts, port/VLAN utilisation, operational alerts and pending approvals. Optional site filter.",
                      _obj({"site_id": I}), True, lambda a: ("GET", "/api/dashboard", {"site_id": a.get("site_id")}, None)),
    "list_sites": ("List sites with status and equipment counts.", _obj({"query": S, "city": S, "status": STATUS}), True,
                   lambda a: ("GET", "/api/sites", {"q": a.get("query"), "city": a.get("city"), "status": a.get("status"), "per_page": 100}, None)),
    "get_site": ("Site details: rooms, racks, documented site links, equipment by category.", _obj({"site_id": I}, ["site_id"]), True,
                 lambda a: ("GET", f"/api/sites/{int(a['site_id'])}", None, None)),
    "list_equipment": ("List equipment, filterable by text, site, category code (PE, AGG, ITN, RAX, ROUTER, SWITCH, SERVER...) and status.",
                       _obj({"query": S, "site_id": I, "category": S, "status": STATUS}), True,
                       lambda a: ("GET", "/api/equipment", {"q": a.get("query"), "site_id": a.get("site_id"), "type": a.get("category"),
                                                            "status": a.get("status"), "per_page": 100}, None)),
    "get_equipment": ("Full equipment record (identity, versions, management IP, placement, support contract).",
                      _obj({"equipment_id": I}, ["equipment_id"]), True, lambda a: ("GET", f"/api/equipment/{int(a['equipment_id'])}", None, None)),
    "list_interfaces": ("Interfaces of one device with allocation state (FREE/RESERVED/ASSIGNED/OUT_OF_SERVICE/NEEDS_VALIDATION), cabling and client.",
                        _obj({"equipment_id": I}, ["equipment_id"]), True,
                        lambda a: ("GET", f"/api/equipment/{int(a['equipment_id'])}/interfaces", None, None)),
    "find_free_ports": ("Find FREE ports, optionally at one site or matching a text (device name).", _obj({"site_id": I, "query": S}), True,
                        lambda a: ("GET", "/api/interfaces", {"allocation_status": "FREE", "site_id": a.get("site_id"), "q": a.get("query"), "per_page": 100}, None)),
    "list_connections": ("Documented links of a device (neighbour, interfaces, technology, bandwidth).", _obj({"equipment_id": I}, ["equipment_id"]), True,
                         lambda a: ("GET", "/api/connections", {"equipment_id": a["equipment_id"], "per_page": 200}, None)),
    "list_vlan_scopes": ("VLAN allocation scopes. With equipment_id, only the scopes that govern that device.", _obj({"equipment_id": I}), True,
                         lambda a: ("GET", "/api/vlan-scopes/compatible", {"equipment_id": a["equipment_id"]}, None) if a.get("equipment_id")
                         else ("GET", "/api/vlan-scopes", None, None)),
    "list_available_vlans": ("VLANs that can be requested in a scope (unverified VLANs are never offered).", _obj({"scope_id": I}, ["scope_id"]), True,
                             lambda a: ("GET", "/api/vlans/allocatable", {"scope_id": a["scope_id"]}, None)),
    "list_subnets": ("IP subnets with utilisation; set pools_only for client pools.", _obj({"query": S, "pools_only": B}), True,
                     lambda a: ("GET", "/api/subnets", {"q": a.get("query"), "pool": "1" if a.get("pools_only") else None, "per_page": 200}, None)),
    "next_free_ips": ("First free addresses of a subnet.", _obj({"subnet_id": I, "count": I}, ["subnet_id"]), True,
                      lambda a: ("GET", f"/api/subnets/{int(a['subnet_id'])}/free", {"count": a.get("count", 5)}, None)),
    "list_clients": ("Client directory search (name, reference, service/ND reference).", _obj({"query": S}), True,
                     lambda a: ("GET", "/api/clients", {"q": a.get("query"), "per_page": 50}, None)),
    "get_client": ("Client with services (PRI/VPLS/Ethernet), access connections and reservation history.", _obj({"client_id": I}, ["client_id"]), True,
                   lambda a: ("GET", f"/api/clients/{int(a['client_id'])}", None, None)),
    "trace_client": ("Documented network path of each client access: access port → ITN/RAX → AGG → PE → backbone.",
                     _obj({"client_id": I}, ["client_id"]), True, lambda a: ("GET", f"/api/clients/{int(a['client_id'])}/trace", None, None)),
    "list_reservations": ("Client access submissions and holds (filter by status, e.g. PENDING_APPROVAL).", _obj({"status": S, "query": S}), True,
                          lambda a: ("GET", "/api/reservations", {"status": a.get("status"), "q": a.get("query"), "per_page": 50}, None)),
    "get_reservation": ("One reservation with its approval history.", _obj({"reservation_id": I}, ["reservation_id"]), True,
                        lambda a: ("GET", f"/api/reservations/{int(a['reservation_id'])}", None, None)),
    "list_incidents": ("Incidents; open_only for OPEN and IN_PROGRESS.", _obj({"open_only": B, "query": S}), True,
                       lambda a: ("GET", "/api/incidents", {"open": "1" if a.get("open_only") else None, "q": a.get("query"), "per_page": 50}, None)),
    "list_vendors": ("Vendor directory with support contacts and equipment counts.", _obj({"query": S}), True,
                     lambda a: ("GET", "/api/manufacturers", {"q": a.get("query")}, None)),
    "get_vendor": ("Vendor details, support contacts and its equipment with support expiry dates.", _obj({"vendor_id": I}, ["vendor_id"]), True,
                   lambda a: ("GET", f"/api/manufacturers/{int(a['vendor_id'])}", None, None)),
    "run_report": ("Run a report (Managers/Administrator): equipment_inventory, equipment_by_category, port_utilisation, vlan_utilisation, "
                   "ip_utilisation, client_accesses, pri_records, vpls_records, reservations, pending_approvals, maintenance_history, team_activity.",
                   _obj({"report": S, "site_id": I, "status": S}, ["report"]), True,
                   lambda a: ("GET", f"/api/reports/{a['report']}", {"site_id": a.get("site_id"), "status": a.get("status")}, None)),
    # ---- writing tools (refused for read-only tokens; role rules still apply)
    "submit_client_access": (
        "Submit a new client access request. Holds the port/VLAN/IP; Users' and Managers' requests then wait for approval. "
        "Get ids from list_equipment / list_interfaces / list_vlan_scopes / list_available_vlans / list_subnets first. "
        "Give client_id for an existing client, or new_client_name + new_client_reference.",
        _obj({"site_id": I, "equipment_id": I, "interface_id": I, "service_type": {"type": "string", "enum": ["PRI", "VPLS", "ETHERNET_ACCESS", "OTHER"]},
              "client_id": I, "new_client_name": S, "new_client_reference": S, "vlan_scope_id": I, "vlan_inventory_id": I,
              "ip_subnet_id": I, "ip_address": S, "bandwidth_mbps": I, "service_reference": S, "description": S, "notes": S},
             ["site_id", "equipment_id", "interface_id", "service_type"]), False,
        lambda a: ("POST", "/api/reservations", None, {
            **{k: a.get(k) for k in ("site_id", "equipment_id", "interface_id", "service_type", "client_id", "vlan_scope_id",
                                     "vlan_inventory_id", "ip_subnet_id", "ip_address", "bandwidth_mbps", "service_reference",
                                     "description", "notes")},
            **({"new_client": {"name": a.get("new_client_name"), "reference": a.get("new_client_reference")}} if not a.get("client_id") else {}),
            "auto_assign": False})),
    "create_incident": ("Register an incident.", _obj({"title": S, "priority": {"type": "string", "enum": ["P1", "P2", "P3", "P4"]},
                                                       "equipment_id": I, "site_id": I, "description": S}, ["title", "priority"]), False,
                        lambda a: ("POST", "/api/incidents", None, {k: a.get(k) for k in ("title", "priority", "equipment_id", "site_id", "description")})),
    "add_incident_comment": ("Add a comment to an incident.", _obj({"incident_id": I, "body": S}, ["incident_id", "body"]), False,
                             lambda a: ("POST", f"/api/incidents/{int(a['incident_id'])}/comments", None, {"body": a["body"]})),
    "set_equipment_status": ("Manually report the operational status of a device (Administrator).", _obj({"equipment_id": I, "status": STATUS, "note": S},
                             ["equipment_id", "status"]), False,
                             lambda a: ("PATCH", f"/api/equipment/{int(a['equipment_id'])}/status", None, {"status": a["status"], "status_note": a.get("note")})),
}


def _tool_list():
    out = []
    for name, (desc, schema, ro, _) in TOOLS.items():
        out.append({"name": name, "title": name.replace("_", " ").capitalize(), "description": desc, "inputSchema": schema,
                    "annotations": {"readOnlyHint": ro, "destructiveHint": False, "openWorldHint": False}})
    return out


def _call_api(token, method, path, params, body):
    client = current_app.test_client()
    params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
    r = client.open(path, method=method, query_string=params, json=body, headers={"Authorization": f"Bearer {token}"})
    data = r.get_json(silent=True)
    return r.status_code, data


def _result(status, data):
    is_error = status >= 400
    if is_error:
        err = (data or {}).get("error", {}) if isinstance(data, dict) else {}
        text = f"Error {status}: {err.get('message', 'request failed')}"
        if err.get("fields"):
            text += "\n" + "\n".join(f"- {k}: {v}" for k, v in err["fields"].items())
        return {"content": [{"type": "text", "text": text}], "isError": True}
    text = json.dumps(data, ensure_ascii=False, default=str)
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT] + "\n…(truncated — narrow the query)"
    res = {"content": [{"type": "text", "text": text}], "isError": False}
    if isinstance(data, dict):
        res["structuredContent"] = data
    return res


def _rpc_error(rid, code, message):
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def _handle(msg, token_raw, token):
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        return _rpc_error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid request")
    rid, method, params = msg.get("id"), msg["method"], msg.get("params") or {}
    if rid is None:  # notification (e.g. notifications/initialized): no response
        return None
    if method == "initialize":
        asked = params.get("protocolVersion")
        return {"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": asked if asked in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": APP_NAME, "title": "NOC-STE", "version": "1.0"},
            "instructions": INSTRUCTIONS + (" This token is READ-ONLY: writing tools will be refused." if token.read_only else ""),
        }}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": _tool_list()}}
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        if name not in TOOLS:
            return _rpc_error(rid, -32602, f"Unknown tool: {name}")
        _, schema, ro, handler = TOOLS[name]
        missing = [k for k in schema.get("required", []) if args.get(k) in (None, "")]
        if missing:
            return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": f"Missing arguments: {', '.join(missing)}"}], "isError": True}}
        if not ro and token.read_only:
            return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text":
                    "This API token is read-only. Create a read-write token in NOC-STE (account menu → API & MCP) to use writing tools."}], "isError": True}}
        try:
            method_, path, qparams, body = handler(args)
        except (KeyError, TypeError, ValueError) as e:
            return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": f"Invalid arguments: {e}"}], "isError": True}}
        status, data = _call_api(token_raw, method_, path, qparams, body)
        return {"jsonrpc": "2.0", "id": rid, "result": _result(status, data)}
    if method in ("resources/list", "prompts/list"):
        return {"jsonrpc": "2.0", "id": rid, "result": {method.split("/")[0]: []}}
    return _rpc_error(rid, -32601, f"Method not found: {method}")


def _origin_ok():
    origin = request.headers.get("Origin")
    if not origin:
        return True
    allowed = current_app.config.get("MCP_ALLOWED_ORIGINS") or []
    host = request.host_url.rstrip("/")
    return origin.rstrip("/") == host or origin in allowed


@bp.route("/mcp", methods=["POST", "GET", "DELETE"])
def mcp_endpoint():
    if not current_app.config.get("MCP_ENABLED", True):
        return jsonify({"error": "MCP is disabled on this server."}), 404
    if not _origin_ok():
        return jsonify({"error": "Origin not allowed."}), 403
    if request.method != "POST":  # stateless server: no SSE stream, no sessions to delete
        return Response(status=405, headers={"Allow": "POST"})
    header = request.headers.get("Authorization", "")
    raw = header[7:].strip() if header.startswith("Bearer ") else ""
    token = load_api_token(raw) if raw.startswith(TOKEN_PREFIX) else None
    if not token:
        return Response(json.dumps({"error": "A valid NOC-STE API token is required (Authorization: Bearer nst_...)."}),
                        status=401, mimetype="application/json",
                        headers={"WWW-Authenticate": 'Bearer realm="NOC-STE", error="invalid_token"'})
    try:
        payload = request.get_json(force=True)
    except Exception:
        return jsonify(_rpc_error(None, -32700, "Parse error")), 400
    if isinstance(payload, list):
        out = [r for r in (_handle(m, raw, token) for m in payload) if r is not None]
        return (jsonify(out), 200) if out else Response(status=202)
    res = _handle(payload, raw, token)
    if res is None:
        return Response(status=202)
    return jsonify(res)
