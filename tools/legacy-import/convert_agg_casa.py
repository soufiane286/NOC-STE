"""Convert the legacy AGG_CASA workbook into NOC-STE Legacy Data Transition sheets.

Usage: python3 -I convert.py <source.xlsx> <output.xlsx>
"""
import ipaddress
import re
import sys
from collections import OrderedDict, defaultdict

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

SRC, OUT = sys.argv[1], sys.argv[2]
wb = openpyxl.load_workbook(SRC, data_only=True)

issues = []  # (severity, sheet, cell/row, problem, what the converter did)


def issue(sev, sheet, where, problem, action):
    row = (sev, sheet.strip(), where, problem, action)
    if any(x[0] == sev and x[1] == row[1] and x[3] == problem for x in issues):
        return  # same problem already reported for this sheet
    issues.append(row)


def clean(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).replace("\xa0", " ").replace("‘", "").replace("’", "").strip()
    return re.sub(r"\s+", " ", s)


def ip_tokens(s):
    """IPv4 addresses (with optional mask) inside a header cell; commas accepted as dots."""
    s = clean(s).replace(",", ".")
    return re.findall(r"\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}(?:\s*/\s*\d{1,2})?", s)


def bare(tok):
    return tok.split("/")[0].strip()


def is_ip(s):
    try:
        ipaddress.IPv4Address(clean(s))
        return True
    except ValueError:
        return False


# ------------------------------------------------------------------ sites

SITE_SHEETS = OrderedDict([  # sheet -> (code, name)
    ("AGG-Colline", ("CASA-COLLINE", "Colline")),
    ("agg maarif", ("CASA-MAARIF", "Maarif")),
    ("agg maarif extension", ("CASA-MAARIF", "Maarif")),
    ("agg ANFA", ("CASA-ANFA", "Anfa")),
    ("AGG NU", ("CASA-NU", "NU")),
    ("AGG BANDEONG", ("CASA-BANDEONG", "Bandoeng")),
    ("AGG FIDA", ("CASA-FIDA", "Fida")),
    ("AGG HaDDAOUIA", ("CASA-HADDAOUIA", "Haddaouia")),
    ("AGG BOUSKOURA", ("CASA-BOUSKOURA", "Bouskoura")),
    ("AGG AIN SEBAA", ("CASA-AIN-SEBAA", "Ain Sebaa")),
    ("AGG GARE", ("CASA-GARE", "Casa Gare")),
    ("AGG AIN HALLOUF", ("CASA-AIN-HALLOUF", "Ain Hallouf")),
    ("AGG OULFA HAY HASSANI", ("CASA-OULFA-HAY-HASSANI", "Oulfa Hay Hassani")),
    ("AGG-RAX721-A-Mediouna", ("CASA-MEDIOUNA", "Mediouna")),
    ("AGG-RAX721-A-LISSASFA", ("CASA-LISSASFA", "Lissasfa")),
    ("AGG-ETIX- 721A", ("CASA-ETIX", "ETIX data center")),
    ("AGG BENY YAKHLAF", ("CASA-BENI-YAKHLEF", "Beni Yakhlef")),
    ("AGG-RAX721-A-BOUSKOURA-ZI ", ("CASA-BOUSKOURA-ZI", "Bouskoura ZI")),
    ("AGG-RAX721-A-Mohammedia-kasba ", ("CASA-MOHAMMEDIA-KASBA", "Mohammedia Kasba")),
])
# Casa sheet: rows "<site> | <city>"
casa_city = {}
for r in wb["Casa"].iter_rows(min_row=2, max_row=13, values_only=True):
    if r[0] and clean(r[0]).lower() != "libre":
        casa_city[clean(r[0]).upper().replace("AGG ", "")] = clean(r[1])
CITY_FIX = {"casa": "Casablanca", "AIN SEBAA": "Casablanca"}

sites = OrderedDict()
for sheet, (code, name) in SITE_SHEETS.items():
    if code in sites:
        continue
    key = {"BANDOENG": "BANDEONG", "CASA GARE": "GARE"}.get(name.upper(), name.upper())
    raw_city = next((c for k, c in casa_city.items() if k == key or k.endswith(key)), "")
    sites[code] = {"code": code, "name": name, "city": CITY_FIX.get(raw_city, CITY_FIX.get(raw_city.lower(), raw_city)) or "",
                   "region": "", "address": "", "latitude": "", "longitude": "", "category": "AGGREGATION",
                   "description": f"Imported from legacy sheet '{sheet.strip()}'."}
sites["CASA-ANFA"]["description"] += " PE8CA-AN-ASR9910 assumed here (AN = Anfa)."
sites["CASA-NU"]["description"] += " PE9CA-NU-ASR9910 assumed here."
issue("CHECK", "Casa", "B2:B13", "Site list has no codes, addresses or coordinates; 244 'libre' placeholder rows.",
      "Created one site per AGG sheet with code CASA-<NAME>, category AGGREGATION. Add addresses/coordinates later in the app.")
for code in ("CASA-MEDIOUNA", "CASA-LISSASFA", "CASA-ETIX", "CASA-BENI-YAKHLEF", "CASA-BOUSKOURA-ZI", "CASA-MOHAMMEDIA-KASBA"):
    issue("CHECK", "Casa", "-", f"Site {code} has an AGG sheet but is not in the Casa site list.", "Created it anyway, city left empty.")

# ------------------------------------------------------------------ AGG / ITN blocks

equipment = OrderedDict()
interfaces = OrderedDict()   # (equipment, port) -> row
subnets = OrderedDict()
ips = OrderedDict()          # address -> row
usage = []                   # (client_name, nd_raw, equipment, port, site_code, sheet, row)

RENAME = {("AGG-RAX721-A-LISSASFA", "ITN221-1-Mediouna"): "ITN221-1-LISSASFA"}


def model_of(name):
    n = name.upper().replace("-", "").replace("_", "").replace(" ", "")
    for m in ("ITN8800", "ITN201", "ITN221"):
        if m in n:
            return m
    return "RAX721" if "721" in n else ""


def norm_ports(p, tdm):
    """'TDM 1/4/4-5-6' -> ['TDM1/4/4', 'TDM1/4/5', 'TDM1/4/6']"""
    m = re.match(r"^(.*?/)(\d+(?:-\d+)+)$", clean(p))
    if m:
        return [norm_port(m.group(1) + n, tdm) for n in m.group(2).split("-")]
    return [norm_port(p, tdm)] if clean(p) else []


NOT_CLIENT = re.compile(r"^(LIEN\b|UPLINK\b|LIEN BB)", re.I)


def norm_port(p, tdm):
    p = clean(p)
    if not p:
        return ""
    m = re.match(r"^(?:ge|gi)\s*(\d+(?:/\d+)+)$", p, re.I)
    if m:
        return f"GE{m.group(1)}"
    m = re.match(r"^(?:tdm)?\s*(\d+(?:/\d+)+)$", p, re.I)
    if m and tdm:
        return f"TDM{m.group(1)}"
    return p


for sheet, (site_code, _) in SITE_SHEETS.items():
    ws = wb[sheet]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    head, labels = rows[0], rows[1]
    for col, lab in enumerate(labels):
        if clean(lab).lower() != "client":
            continue
        has_rax = col > 0 and clean(labels[col - 1]).lower() == "ip rax"
        is_tdm = "tdm" in clean(labels[col + 2] if col + 2 < len(labels) else "").lower()
        raw_name = clean(head[col])
        name = RENAME.get((sheet.strip(), raw_name), raw_name)
        if name != raw_name:
            issue("CHECK", sheet, f"{get_column_letter(col + 1)}1",
                  f"Device name '{raw_name}' is already used on sheet AGG-RAX721-A-Mediouna with another IP (copy-paste?).",
                  f"Imported as '{name}'. Rename it in the app if the real name is different.")
        extras = [clean(head[c]) for c in range(col + 1, min(col + 4, len(head))) if c < len(head) and clean(head[c])]
        toks = [t for e in extras for t in ip_tokens(e)]
        mgmt = next((bare(t) for t in toks if bare(t).startswith("10.102.0.")), "")
        if any("," in e for e in extras):
            issue("FIXED", sheet, f"{get_column_letter(col + 2)}1:{get_column_letter(col + 4)}1",
                  f"IP written with commas ({', '.join(e for e in extras if ',' in e)}).", "Read commas as dots.")
        cat = "ITN" if "ITN" in name.upper() else "AGG"
        desc = [f"Legacy sheet '{sheet.strip()}'."]
        other = [e for e in extras if not ip_tokens(e) or bare(ip_tokens(e)[0]) != mgmt]
        if other:
            desc.append("Header notes: " + " · ".join(other))
        if name in equipment:
            issue("ERROR", sheet, f"{get_column_letter(col + 1)}1", f"Device '{name}' appears twice.", "Kept the first one.")
            continue
        equipment[name] = {"name": name, "site": site_code, "category": cat, "hostname": "", "manufacturer": "",
                           "model": model_of(name), "serial_number": "", "asset_ref": "", "management_ip": mgmt,
                           "mac_address": "", "hardware_version": "", "software_version": "", "description": " ".join(desc)}
        if not mgmt:
            issue("CHECK", sheet, f"{get_column_letter(col + 1)}1", f"No 10.102.0.x management IP for '{name}'.", "Management IP left empty.")

        # RAX subnet: the /26 containing the first RAX address of the block
        rax_ips = [clean(r[col - 1]) for r in rows[2:] if has_rax and is_ip(r[col - 1])]
        if rax_ips:
            net = ipaddress.ip_network(f"{rax_ips[0]}/26", strict=False)
            gw = next((bare(t) for t in toks if ipaddress.ip_address(bare(t)) in net and not bare(t).startswith("10.102.")), "")
            declared = next((t for t in toks if "/" in t and not bare(t).startswith("10.102.")), "")
            if declared and ipaddress.ip_network(declared.replace(" ", ""), strict=False) != net:
                issue("CHECK", sheet, f"{get_column_letter(col + 2)}1", f"Header says {declared} but the RAX addresses are in {net}.",
                      f"Used {net} (from the addresses).")
            if str(net) not in subnets:
                subnets[str(net)] = {"cidr": str(net), "network_domain": "GLOBAL", "name": f"RAX {name}", "purpose": "CLIENT",
                                     "gateway": gw, "site": site_code, "description": f"Client RAX addresses behind {name}."}
            stray = [a for a in rax_ips if ipaddress.ip_address(a) not in net]
            for a in stray:
                issue("CHECK", sheet, "column " + get_column_letter(col), f"RAX address {a} is outside {net}.", "Imported; no subnet will contain it.")

        port_col = col + 2
        for i, r in enumerate(rows[2:], start=3):
            g = lambda c: clean(r[c]) if c < len(r) else ""  # noqa: E731
            client, nd, raw_port = g(col).rstrip("_ ").strip(), g(col + 1), g(port_col)
            rax = g(col - 1) if has_rax else ""
            if has_rax and rax and not is_ip(rax):
                issue("ERROR", sheet, f"{get_column_letter(col)}{i}:{get_column_letter(port_col + 1)}{i}",
                      f"Row is shifted one column left under {name} ('{rax}' / '{client}' / '{raw_port}') — looks like ITN port notes.",
                      "Not imported. Check the ITN block on the same sheet.")
                continue
            ports = norm_ports(raw_port, is_tdm)
            if len(ports) > 1:
                issue("FIXED", sheet, f"{get_column_letter(port_col + 1)}{i}", f"Port range '{raw_port}'.", f"Expanded to {', '.join(ports)}.")
            tdm_ip = g(col + 3) if is_tdm and col + 3 < len(labels) and "ip" in clean(labels[col + 3]).lower() else ""
            if not (client or nd or ports or rax):
                continue
            free = client.upper() in ("", "RELEASE", "LIBRE", "FREE")
            if client.upper() in ("RELEASE", "LIBRE"):
                issue("FIXED", sheet, f"{get_column_letter(col + 1)}{i}", f"Client cell says '{client}'.", "Treated as a free port, no client created.")
            link = bool(NOT_CLIENT.match(client))
            if link:
                issue("FIXED", sheet, f"{get_column_letter(col + 1)}{i}", f"'{client}' is a backbone/uplink, not a client.",
                      "Port described as a backbone/uplink; no client or service created. Document the link in Topology.")
            note = "" if free else (("BACKBONE/UPLINK: " if link else "") + client + (f" · ND {nd}" if nd else ""))
            if rax:
                note += f" · RAX IP {rax}" if note else f"RAX IP {rax}"
            if tdm_ip:
                note += f" · {tdm_ip}"
            for port in ports:
                if not re.match(r"^(GE|TDM)\d+(/\d+)+$", port):
                    issue("CHECK", sheet, f"{get_column_letter(port_col + 1)}{i}", f"Unusual port name '{port}'.", "Kept as written.")
                key = (name, port)
                if key in interfaces:
                    prev = interfaces[key]
                    if note and note not in prev["description"]:
                        prev["description"] = (prev["description"].replace("Free in legacy sheet", "") + " | " + note).strip(" |")[:500]
                        issue("CHECK", sheet, f"{get_column_letter(port_col + 1)}{i}",
                              f"Port {name} {port} is listed twice (rows {prev['_row']} and {i}).", "One interface; both entries kept in its description.")
                else:
                    interfaces[key] = {"equipment": name, "name": port, "if_type": "TDM" if port.startswith("TDM") else "GIGABIT_ETHERNET",
                                       "speed_mbps": "" if port.startswith("TDM") else 1000, "allocation_status": "",
                                       "description": (note or "Free in legacy sheet")[:500], "_row": i}
            if not ports and client and not free:
                issue("CHECK", sheet, f"{get_column_letter(col + 1)}{i}", f"Client '{client}' has no port.", "Client imported; no interface link.")
            first_port = ports[0] if ports else ""
            if rax and not free:
                if rax in ips:
                    p = ips[rax]
                    if client.lower() != p["_client"].lower() or first_port != p["interface"]:
                        issue("ERROR", sheet, f"{get_column_letter(col)}{i}",
                              f"RAX IP {rax} is used twice: '{p['_client']}' on {p['interface']} and '{client}' on {first_port}.",
                              "Linked to the first entry; the second is noted in the description. Fix in IPAM.")
                        p["description"] = (p["description"] + f" | ALSO {client} on {first_port}")[:500]
                else:
                    ips[rax] = {"address": rax, "network_domain": "GLOBAL", "equipment": name, "interface": first_port, "dns_name": "",
                                "description": client + (f" · ND {nd}" if nd else ""), "_client": client}
            if client and not free and not link:
                usage.append((client, nd, name, ", ".join(ports), site_code, sheet.strip(), i))

# PE devices (IP PE CVLAN sheet)
for pe, site in (("PE8CA-AN-ASR9910", "CASA-ANFA"), ("PE9CA-NU-ASR9910", "CASA-NU")):
    equipment[pe] = {"name": pe, "site": site, "category": "PE", "hostname": "", "manufacturer": "", "model": "ASR9910",
                     "serial_number": "", "asset_ref": "", "management_ip": "", "mac_address": "", "hardware_version": "",
                     "software_version": "", "description": "From legacy sheet 'IP PE CVLAN'. Site inferred from the name — verify."}
issue("CHECK", "IP PE CVLAN", "A1, A24", "PE site not stated.", "PE8CA-AN → CASA-ANFA, PE9CA-NU → CASA-NU (from the names).")

# ------------------------------------------------------------------ VLANs + PE pools

vlans = []
ws = wb["IP PE CVLAN "]
pe = "PE8CA-AN-ASR9910"
for i, r in enumerate(ws.iter_rows(values_only=True), start=1):
    a = clean(r[0])
    if a.startswith("PE"):
        pe = a
        continue
    if a.lower().startswith("xxx"):
        issue("FIXED", "IP PE CVLAN", f"A{i}", "Separator row 'xxxxxxxxxx'.", "Ignored.")
        continue
    m = re.match(r"^#?\s*(\d+)$", a)
    if m:
        vid = int(m.group(1))
        if any(v["scope"] == pe and v["vlan_id"] == vid for v in vlans):
            issue("ERROR", "IP PE CVLAN", f"A{i}", f"VLAN {vid} listed twice for {pe}.", "Kept once.")
        else:
            vlans.append({"scope": pe, "vlan_id": vid, "name": "", "description": f"Listed for {pe} in legacy sheet (row {i}).", "status": ""})
    n = clean(r[13]) if len(r) > 13 else ""
    m = re.match(r"^#?\s*(\d+)$", n)
    if m and i > 2:
        vid = int(m.group(1))
        if not any(v["scope"] == "PE8CA-AN-ASR9910" and v["vlan_id"] == vid for v in vlans):
            vlans.append({"scope": "PE8CA-AN-ASR9910", "vlan_id": vid, "name": "", "description": "CVLAN range 3300–3399 (legacy column N).", "status": ""})
    for c, label in ((5, "IP DATA"), (9, "IP PRI")):
        v = clean(r[c]) if len(r) > c else ""
        if is_ip(v) and v not in ips:
            ips[v] = {"address": v, "network_domain": "GLOBAL", "equipment": "", "interface": "", "dns_name": "",
                      "description": f"PE8CA-AN-ASR9910 {label} pool (legacy, unassigned)", "_client": ""}
issue("FIXED", "IP PE CVLAN", "J3:J80", "IP PRI cells start with a non-breaking space.", "Removed it.")
issue("CHECK", "IP PE CVLAN", "F3:F80, J3:J80", "IP DATA / IP PRI pools have no subnet mask.",
      "Imported the 156 addresses without a subnet (the importer will warn 'no subnet'). Create the subnets first if you know them.")

# ------------------------------------------------------------------ Casa sheet unmatched PRI/VLAN rows

casa = list(wb["Casa"].iter_rows(values_only=True))
for i in range(286, len(casa) + 1):
    r = casa[i - 1]
    g = lambda c: clean(r[c]) if c < len(r) else ""  # noqa: E731
    if g(3) not in ("PRI", "VLAN") or not g(9):
        if g(3) == "PRI":
            issue("FIXED", "Casa", f"D{i}", "Empty PRI row.", "Ignored.")
        continue
    client, nd = g(9), g(10)
    usage.append((client, nd, "", "", "", "Casa", i, g(3)))
    for addr, what in ((g(11), "client IP"), (g(12), "AGG IP"), (g(19), "client IP")):
        if is_ip(addr) and addr not in ips:
            ips[addr] = {"address": addr, "network_domain": "GLOBAL", "equipment": "", "interface": "", "dns_name": "",
                         "description": f"{client} {what} (legacy, no site identified)", "_client": client}
issue("CHECK", "Casa", "D287:V298", "PRI/VLAN rows with 'NO SITE IDENTIFIER'.", "Clients, services and IPs imported without a site or port.")

# ------------------------------------------------------------------ clients & services

TOKEN = re.compile(r"VPNLL\d+R?|VPLL\d+|LLIN\d+R?|LL\+\d+|LL\d+|LAN\d+|MOY[A-Z]*\d+|PRI0?5\d{8}|0?5\d{8}(?:/\d{6})?|\d{6,8}")


def nd_tokens(raw, where):
    s = clean(raw).upper()
    s = re.sub(r"(VPNLL|VPLL|LLIN|LL\+|LAN|MOY)\s+(\d)", r"\1\2", s)
    s = re.sub(r"\b(0?5\d{2,3})((?: \d{2,3}){2,4})\b", lambda m: m.group(1) + m.group(2).replace(" ", ""), s)  # 0522 54 81 50
    if "LL+LL+" in s:
        issue("FIXED", *where, f"ND '{raw}' contains 'LL+LL+'.", "Read as a single 'LL+'.")
        s = s.replace("LL+LL+", "LL+")
    out = []
    for t in TOKEN.findall(s):
        t = t.replace("PRI", "")
        if "/" in t:  # 0522460930/460728 -> two numbers
            base, suf = t.split("/")
            base = base if base.startswith("0") else "0" + base
            out += [base, base[:-len(suf)] + suf]
            continue
        if re.fullmatch(r"5\d{8}", t):
            t = "0" + t
        elif re.fullmatch(r"\d{6,8}", t):
            issue("CHECK", *where, f"ND '{t}' is not a valid 10-digit number (in '{raw}').", "Imported as written, type OTHER.")
        out.append(t)
    rest = TOKEN.sub("", s)
    rest = re.sub(r"\b(ET|ADM|TOUR|VOYAGE)\b|[;,:/+\-_ ]", "", rest)
    if rest and not out:
        issue("CHECK", *where, f"ND '{raw}' has no recognisable reference.", "No service created.")
    return list(OrderedDict.fromkeys(out))


def stype(tok, hint=None):
    if re.fullmatch(r"0\d{9}", tok):
        return "PRI"
    if hint == "PRI":
        return "PRI"
    if re.match(r"VPNLL|VPLL|LLIN|LL\+|LL\d|LAN", tok):
        return "ETHERNET_ACCESS"
    return "OTHER"


def ckey(n):
    return re.sub(r"[^A-Z0-9]", "", n.upper())


clients = OrderedDict()
services = OrderedDict()
for u in usage:
    client, nd, eq, port, site, sheet, row = u[:7]
    hint = u[7] if len(u) > 7 else None
    k = ckey(client)
    if not k:
        continue
    c = clients.setdefault(k, {"reference": "CL-" + re.sub(r"[^A-Z0-9]+", "-", client.upper()).strip("-")[:40], "name": client.rstrip("_ ").strip(),
                               "address": "", "contact_name": "", "contact_phone": "", "contact_email": "", "site": site,
                               "technical_description": [], "_sites": set(), "_names": set()})
    c["_names"].add(client)
    if site:
        c["_sites"].add(site)
    if eq:
        c["technical_description"].append(f"{eq} {port}".strip())
    for t in nd_tokens(nd, (sheet, f"row {row}")):
        if t in services:
            if services[t]["_ckey"] != k:
                issue("CHECK", sheet, f"row {row}", f"ND {t} is listed for '{services[t]['_cname']}' and '{client}'.",
                      f"Service kept under '{services[t]['_cname']}'.")
            continue
        st = stype(t, hint)
        services[t] = {"client_reference": c["reference"], "service_type": st, "reference": t,
                       "name": f"{'PRI' if st == 'PRI' else 'Access'} {t}", "bandwidth_mbps": "", "status": "ACTIVE",
                       "number_range": "", "pilot_number": t if st == "PRI" and re.fullmatch(r"0\d{9}", t) else "",
                       "channels": "", "signaling": "", "vpls_name": "", "vpls_id": "",
                       "description": f"From legacy sheet '{sheet}' row {row}" + (f", {eq} {port}" if eq else ""), "_ckey": k, "_cname": client}

refs = defaultdict(list)
for k, c in clients.items():
    if len(c["_sites"]) != 1:
        c["site"] = ""
    if len(c["_names"]) > 1:
        issue("FIXED", "(all)", c["reference"], f"Same client written differently: {sorted(c['_names'])}.", f"Merged into one client '{c['name']}'.")
    td = list(OrderedDict.fromkeys(c["technical_description"]))
    c["technical_description"] = ("Legacy ports: " + ", ".join(td))[:1000] if td else ""
    refs[c["reference"]].append(k)
for ref, ks in refs.items():  # truncated names could collide
    for n, k in enumerate(ks[1:], start=2):
        clients[k]["reference"] = f"{ref}-{n}"
        for s in services.values():
            if s["_ckey"] == k:
                s["client_reference"] = clients[k]["reference"]

# ------------------------------------------------------------------ write workbook

COLS = {
    "1_sites": ["code", "name", "city", "region", "address", "latitude", "longitude", "category", "description"],
    "2_equipment": ["name", "site", "category", "hostname", "manufacturer", "model", "serial_number", "asset_ref", "management_ip",
                    "mac_address", "hardware_version", "software_version", "description"],
    "3_interfaces": ["equipment", "name", "if_type", "speed_mbps", "allocation_status", "description"],
    "4_subnets": ["cidr", "network_domain", "name", "purpose", "gateway", "site", "description"],
    "5_ip_addresses": ["address", "network_domain", "equipment", "interface", "dns_name", "description"],
    "6_vlans": ["scope", "vlan_id", "name", "description", "status"],
    "7_clients": ["reference", "name", "address", "contact_name", "contact_phone", "contact_email", "site", "technical_description"],
    "8_services": ["client_reference", "service_type", "reference", "name", "bandwidth_mbps", "status", "number_range", "pilot_number",
                   "channels", "signaling", "vpls_name", "vpls_id", "description"],
}
DATA = {"1_sites": list(sites.values()), "2_equipment": list(equipment.values()), "3_interfaces": list(interfaces.values()),
        "4_subnets": list(subnets.values()), "5_ip_addresses": list(ips.values()), "6_vlans": vlans,
        "7_clients": list(clients.values()), "8_services": list(services.values())}
WHAT = {"1_sites": "Sites", "2_equipment": "Equipment", "3_interfaces": "Interfaces & ports", "4_subnets": "Subnets",
        "5_ip_addresses": "IP addresses", "6_vlans": "VLAN inventory", "7_clients": "Clients", "8_services": "Services (PRI / VPLS / other)"}

out = openpyxl.Workbook()
info = out.active
info.title = "READ ME"
HEAD = PatternFill("solid", fgColor="1F2A44")
lines = [
    ("NOC-STE — legacy import pack for AGG_CASA", True),
    (f"Source: {SRC.split('/')[-1]}", False),
    ("", False),
    ("How to import (Legacy Data Transition → New import):", True),
    ("Import the numbered sheets in order. For each one: choose the file, choose 'What does this file contain?', then pick the sheet.", False),
    ("Column headers already match NOC-STE field names, so mapping is automatic. Review warnings, then commit.", False),
    ("", False),
]
for name, rows in DATA.items():
    lines.append((f"  {name}  →  {WHAT[name]}  ({len(rows)} rows)", False))
lines += [
    ("", False),
    ("Before step 6 (VLANs): in VLAN Management create two scopes named exactly PE8CA-AN-ASR9910 and PE9CA-NU-ASR9910", True),
    ("(scope type PE, linked to the PE of the same name). VLAN scopes can't be created by import.", False),
    ("", False),
    ("What to expect:", True),
    ("• Ports, VLANs and IPs arrive as NEEDS_VALIDATION — legacy data is never treated as verified. Confirm them in the app.", False),
    ("• Client-to-port links are NOT created as active connections; they're recorded in the interface/IP descriptions", False),
    ("  and the client's technical description. Create real access connections through the reservation workflow.", False),
    ("• Service type rule: 10-digit phone numbers → PRI (pilot number filled); VPNLL/LLIN/LL+/LAN references → ETHERNET_ACCESS;", False),
    ("  anything else (MOY…, short numbers) → OTHER. All services are ACTIVE. Change any of these in the sheet before import if needed.", False),
    ("• Equipment status starts as UNKNOWN. Manufacturer left empty (not in the source).", False),
    ("", False),
    (f"The 'Issues' sheet lists {len(issues)} problems found in the source and what was done about each. Review the CHECK and ERROR lines.", True),
    ("", False),
    ("PRI ITN 201 notes from the source:", True),
] + [(f"• {clean(r[0])}", False) for r in list(wb["PRI ITN 201"].iter_rows(values_only=True))[1:3]]
for i, (t, b) in enumerate(lines, start=1):
    c = info.cell(row=i, column=1, value=t)
    c.font = Font(bold=b, size=14 if i == 1 else 11)
info.column_dimensions["A"].width = 130

for name, cols in COLS.items():
    ws = out.create_sheet(name)
    ws.append(cols)
    for r in DATA[name]:
        ws.append([r.get(c, "") if not isinstance(r.get(c), (set, list)) else "" for c in cols])
    for j, c in enumerate(cols, start=1):
        cell = ws.cell(row=1, column=j)
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), HEAD
        width = max([len(str(c))] + [len(str(ws.cell(row=k, column=j).value or "")) for k in range(2, min(ws.max_row, 200) + 1)])
        ws.column_dimensions[get_column_letter(j)].width = min(max(10, width + 2), 60)
    for row in ws.iter_rows(min_row=2):  # keep NDs / numbers as text
        for cell in row:
            if isinstance(cell.value, str):
                cell.number_format = "@"
    ws.freeze_panes = "A2"

iss = out.create_sheet("Issues")
iss.append(["severity", "source sheet", "where", "problem", "what the converter did"])
order = {"ERROR": 0, "CHECK": 1, "FIXED": 2}
for r in sorted(issues, key=lambda x: (order[x[0]], x[1])):
    iss.append(list(r))
for j, w in enumerate((10, 26, 16, 80, 80), start=1):
    iss.column_dimensions[get_column_letter(j)].width = w
    iss.cell(row=1, column=j).font, iss.cell(row=1, column=j).fill = Font(bold=True, color="FFFFFF"), HEAD
colors = {"ERROR": "F8D7DA", "CHECK": "FFF3CD", "FIXED": "D1E7DD"}
for row in iss.iter_rows(min_row=2):
    row[0].fill = PatternFill("solid", fgColor=colors[row[0].value])
    for c in row[3:]:
        c.alignment = Alignment(wrap_text=True, vertical="top")
iss.freeze_panes = "A2"
iss.auto_filter.ref = iss.dimensions
out.save(OUT)

print({k: len(v) for k, v in DATA.items()})
print({s: sum(1 for x in issues if x[0] == s) for s in order})
