"""Network graph helpers built only from documented connections and relationships."""
from collections import deque

from sqlalchemy import or_

from .models import Connection, Equipment, EquipmentRelationship

# Hierarchy used to orient paths and lay out topology: lower = closer to the core.
RANK = {"PE": 0, "ROUTER": 1, "FIREWALL": 1, "AGG": 2, "OPTICAL": 2, "ITN": 3, "RAX": 3, "MSAN": 3, "SWITCH": 3}


def rank(e: Equipment) -> int:
    return RANK.get(e.equipment_type.code, 4)


def adjacency(equipment_ids=None):
    """{equipment_id: [(neighbour_id, edge_info)]} from connections + uplink relationships."""
    adj = {}
    q = Connection.query
    if equipment_ids is not None:
        q = q.filter(or_(Connection.a_equipment_id.in_(equipment_ids), Connection.b_equipment_id.in_(equipment_ids)))
    for c in q:
        info = {"connection_id": c.id, "technology": c.technology, "kind": c.kind, "status": c.status}
        adj.setdefault(c.a_equipment_id, []).append((c.b_equipment_id, info | {
            "from_interface": c.a_interface.name if c.a_interface else None,
            "to_interface": c.b_interface.name if c.b_interface else None}))
        adj.setdefault(c.b_equipment_id, []).append((c.a_equipment_id, info | {
            "from_interface": c.b_interface.name if c.b_interface else None,
            "to_interface": c.a_interface.name if c.a_interface else None}))
    for r in EquipmentRelationship.query.filter(EquipmentRelationship.relation_type.in_(("UPLINK", "BACKUP_UPLINK"))):
        info = {"relationship_id": r.id, "technology": r.relation_type, "kind": "RELATIONSHIP", "status": None,
                "from_interface": None, "to_interface": None}
        adj.setdefault(r.from_equipment_id, []).append((r.to_equipment_id, info))
        adj.setdefault(r.to_equipment_id, []).append((r.from_equipment_id, info))
    return adj


def path_to_core(start_id: int, max_depth: int = 10):
    """Shortest documented path from a device to the nearest PE (or, failing that, to the most core-ward device)."""
    adj = adjacency()
    eqs = {e.id: e for e in Equipment.query.all()}
    if start_id not in eqs:
        return [], False
    prev = {start_id: None}
    dq = deque([(start_id, 0)])
    best = start_id
    while dq:
        node, d = dq.popleft()
        if eqs[node].equipment_type.code == "PE":
            best = node
            break
        if rank(eqs[node]) < rank(eqs[best]):
            best = node
        if d >= max_depth:
            continue
        for nb, info in adj.get(node, []):
            if nb not in prev and nb in eqs:
                prev[nb] = (node, info)
                dq.append((nb, d + 1))
    chain = []
    cur = best
    while cur is not None:
        p = prev[cur]
        chain.append((cur, p[1] if p else None))
        cur = p[0] if p else None
    chain.reverse()  # start → core
    hops = []
    for i, (eid, _) in enumerate(chain):
        link = chain[i + 1][1] if i + 1 < len(chain) else None
        hops.append({"equipment": eqs[eid], "link_to_next": link})
    return hops, eqs[best].equipment_type.code == "PE"


def upstream_pes(equipment_id: int, max_depth: int = 8) -> set[int]:
    """PE devices reachable from a device through documented links (stops expanding at PEs)."""
    adj = adjacency()
    eqs = {e.id: e.equipment_type.code for e in Equipment.query.all()}
    seen, found = {equipment_id}, set()
    dq = deque([(equipment_id, 0)])
    while dq:
        node, d = dq.popleft()
        if eqs.get(node) == "PE":
            found.add(node)
            if node != equipment_id:
                continue
        if d >= max_depth:
            continue
        for nb, _ in adj.get(node, []):
            if nb not in seen:
                seen.add(nb)
                dq.append((nb, d + 1))
    return found
