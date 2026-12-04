import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Cable, Layers, Pencil, Plus, Trash2 } from "lucide-react";
import { api, ApiError, qs } from "../lib/api";
import { useApi, useDebounced } from "../lib/hooks";
import { useAuth } from "../lib/auth";
import {
  ALLOCATION_STATUSES, INTERFACE_TYPES, OP_STATUSES, LINK_TECHNOLOGIES, RELATIONSHIP_TYPES, type Conn, type Iface, type Page,
} from "../lib/types";
import { useCrumbs } from "../components/Layout";
import { Confirm, cx, Empty, ErrorBox, human, Loading, PageHeader, Pagination, Pill, stateHex, StatusBadge, useToast } from "../components/ui";
import { FormModal, type FieldDef } from "../components/FormModal";
import { BulkSelect, fetchAllIds, RowBox, SelectAllBox, SelectionBar, useBulk, useSelection, type Selection } from "../components/Bulk";

const IF_FIELDS: FieldDef[] = [
  { k: "name", label: "Interface name", required: true, type: "mono" },
  { k: "if_type", label: "Type", type: "select", options: INTERFACE_TYPES, required: true },
  { k: "speed_mbps", label: "Speed (Mbps)", type: "number" },
  { k: "mac_address", label: "MAC address", type: "mono" },
  { k: "admin_status", label: "Administrative status", type: "select", options: ["UP", "DOWN"] },
  { k: "allocation_status", label: "Allocation", type: "select", options: ["FREE", "OUT_OF_SERVICE", "NEEDS_VALIDATION"],
    hint: "RESERVED / ASSIGNED are set by the reservation workflow." },
  { k: "is_shared", label: "Shared port", type: "checkbox", placeholder: "Can carry several client accesses (trunk)" },
  { k: "description", label: "Description", span: true },
];

/** Port grid + table for one device (equipment detail tab). */
export function EquipmentInterfaces({ equipmentId }: { equipmentId: number }) {
  const { can } = useAuth();
  const admin = can("network.manage");
  const { data, error, loading, reload } = useApi<{ items: Iface[]; counts: Record<string, number> }>(`/api/equipment/${equipmentId}/interfaces`);
  const [edit, setEdit] = useState<Iface | "new" | null>(null);
  const [bulk, setBulk] = useState(false);
  const [del, setDel] = useState<Iface | null>(null);
  const [filter, setFilter] = useState("");
  const toast = useToast();

  // All hooks must run on every render, before any early return.
  const items = (data?.items ?? []).filter((i) => !filter || i.allocation_status === filter);
  const sel = useSelection(items.map((i) => i.id));
  const bulkOps = useBulk("interfaces", () => { sel.clear(); reload(); });
  const [confirmBulkDel, setConfirmBulkDel] = useState(false);

  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} onRetry={reload} />;

  const remove = async () => {
    try { await api.del(`/api/interfaces/${del!.id}`); toast("ok", "Interface deleted."); reload(); }
    catch (e) { toast("err", (e as ApiError).message); } finally { setDel(null); }
  };

  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        {ALLOCATION_STATUSES.map((s) => (
          <button key={s} onClick={() => setFilter(filter === s ? "" : s)}
            className={cx("flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs", filter === s ? "border-accent bg-accent/10" : "border-line hover:bg-panel2")}>
            <span className="h-2 w-2 rounded-sm" style={{ background: stateHex(s) }} />{human(s)}
            <span className="tabular-nums text-muted">{data?.counts[s] ?? 0}</span>
          </button>
        ))}
        {admin && <div className="ml-auto flex gap-2">
          <button className="btn-secondary" onClick={() => setBulk(true)}><Layers className="h-4 w-4" />Generate series</button>
          <button className="btn-primary" onClick={() => setEdit("new")}><Plus className="h-4 w-4" />Interface</button>
        </div>}
      </div>

      {!data?.items.length ? <div className="card"><Empty title="No interfaces documented" hint={admin ? "Add interfaces one by one or generate a numbered series." : undefined} /></div> : (
        <>
          <div className="card mb-3 p-3">
            <div className="flex flex-wrap gap-1">
              {data.items.map((i) => (
                <div key={i.id} title={`${i.name} — ${human(i.allocation_status)}${i.client ? ` — ${i.client.name}` : ""}${i.connections?.length ? ` — to ${i.connections[0].equipment.name}` : ""}`}
                  className="flex h-9 w-14 flex-col items-center justify-center rounded border text-[9px] font-mono leading-tight"
                  style={{ borderColor: stateHex(i.allocation_status), background: `${stateHex(i.allocation_status)}22` }}>
                  <span className="max-w-full truncate px-0.5">{i.name.split(/[/:]/).slice(-2).join("/")}</span>
                  {(i.connections?.length || i.client) ? <span className="h-1 w-1 rounded-full bg-fg/70" /> : null}
                </div>
              ))}
            </div>
            <div className="mt-2 text-[11px] text-muted">Dot = cabled or serving a client. Hover a port for details.</div>
          </div>
          <div className="card overflow-x-auto">
            {admin && <IfBulkBar sel={sel} bulk={bulkOps} total={items.length} onDelete={() => setConfirmBulkDel(true)} />}
            <Confirm open={confirmBulkDel} onClose={() => setConfirmBulkDel(false)} title={`Delete ${sel.count} interface(s)?`}
              message="Ports held by a reservation or used by a client access are skipped and reported."
              onConfirm={async () => { setConfirmBulkDel(false); await bulkOps.run("delete", [...sel.selected], {}, "Deleted"); }} />
            <table className="w-full">
              <thead className="border-b border-line"><tr>
                {admin && <th className="th w-8"><SelectAllBox s={sel} /></th>}
                <th className="th">Interface</th><th className="th">Type</th><th className="th">Speed</th><th className="th">Allocation</th>
                <th className="th">Connected to</th><th className="th">Client</th><th className="th">Oper.</th><th className="th">Description</th><th className="th" />
              </tr></thead>
              <tbody className="divide-y divide-line/70">
                {items.map((i) => (
                  <tr key={i.id} className={cx(sel.has(i.id) && "bg-accent/10")}>
                    {admin && <td className="td"><RowBox s={sel} id={i.id} /></td>}
                    <td className="td mono">{i.name}{i.admin_status === "DOWN" && <span className="ml-1.5 text-[10px] text-red-400">admin down</span>}{i.is_shared && <span className="ml-1.5 text-[10px] text-muted">shared</span>}</td>
                    <td className="td text-muted">{human(i.if_type)}</td>
                    <td className="td tabular-nums text-muted">{i.speed_mbps ? `${i.speed_mbps >= 1000 ? i.speed_mbps / 1000 + "G" : i.speed_mbps + "M"}` : "—"}</td>
                    <td className="td"><Pill value={i.allocation_status} />{i.held_by_reservation_id && <Link className="ml-1 text-[11px] text-accent" to={`/reservations/${i.held_by_reservation_id}`}>hold</Link>}</td>
                    <td className="td">{i.connections?.map((c) => <div key={c.id}><Link className="hover:text-accent" to={`/equipment/${c.equipment.id}`}>{c.equipment.name}</Link>{c.interface && <span className="mono text-muted"> {c.interface.name}</span>}</div>) ?? "—"}</td>
                    <td className="td">{i.client ? <Link className="hover:text-accent" to={`/clients/${i.client.id}`}>{i.client.name}</Link> : "—"}</td>
                    <td className="td"><StatusBadge status={i.status} /></td>
                    <td className="td max-w-[220px] truncate text-muted">{i.description}</td>
                    <td className="td whitespace-nowrap text-right">{admin && <>
                      <button className="btn-ghost p-1.5" onClick={() => setEdit(i)}><Pencil className="h-3.5 w-3.5" /></button>
                      <button className="btn-ghost p-1.5 text-red-400" onClick={() => setDel(i)}><Trash2 className="h-3.5 w-3.5" /></button></>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      <FormModal open={!!edit} onClose={() => setEdit(null)} onSaved={reload} wide
        title={edit === "new" ? "New interface" : `Edit ${edit && edit.name}`}
        url={edit && edit !== "new" ? `/api/interfaces/${edit.id}` : `/api/equipment/${equipmentId}/interfaces`}
        method={edit === "new" ? "post" : "put"} fields={IF_FIELDS}
        initial={edit && edit !== "new" ? { ...edit, row_version: edit.row_version } : { if_type: "GIGABIT_ETHERNET", admin_status: "UP", allocation_status: "FREE", is_shared: false }}
        transform={(b) => edit && edit !== "new" ? { ...b, row_version: edit.row_version } : b} />
      <FormModal open={bulk} onClose={() => setBulk(false)} onSaved={reload} wide title="Generate interface series" submitLabel="Generate"
        url={`/api/equipment/${equipmentId}/interfaces/bulk`}
        intro="Creates names like prefix + number + suffix. Nothing is created if any name already exists."
        initial={{ prefix: "GigabitEthernet0/0/", start: 0, end: 23, if_type: "GIGABIT_ETHERNET", speed_mbps: 1000, allocation_status: "FREE" }}
        fields={[
          { k: "prefix", label: "Prefix", type: "mono", required: true }, { k: "suffix", label: "Suffix", type: "mono" },
          { k: "start", label: "First number", type: "number", required: true }, { k: "end", label: "Last number", type: "number", required: true },
          { k: "if_type", label: "Type", type: "select", options: INTERFACE_TYPES, required: true }, { k: "speed_mbps", label: "Speed (Mbps)", type: "number" },
          { k: "allocation_status", label: "Initial allocation", type: "select", options: ["FREE", "NEEDS_VALIDATION", "OUT_OF_SERVICE"],
            hint: "Use NEEDS_VALIDATION if availability has not been verified on site." },
        ]} />
      <Confirm open={!!del} onClose={() => setDel(null)} onConfirm={remove} title={`Delete ${del?.name}?`}
        message="Ports held by a reservation or used by a client access cannot be deleted. Connections on this port lose their interface reference." />
    </>
  );
}

type EqOpt = { id: number; name: string; site: { code: string } };

export function ConnectionsPanel({ equipmentId }: { equipmentId: number }) {
  const { can } = useAuth();
  const admin = can("network.manage");
  const { data, reload } = useApi<Page<Conn>>(`/api/connections?equipment_id=${equipmentId}&per_page=200`);
  const rels = useApi<{ id: number; from: { id: number; name: string }; to: { id: number; name: string }; relation_type: string; description: string | null }[]>(`/api/equipment/${equipmentId}/relationships`);
  const [open, setOpen] = useState(false);
  const [relOpen, setRelOpen] = useState(false);
  const [peer, setPeer] = useState<string>("");
  const eqs = useApi<Page<EqOpt>>(open || relOpen ? "/api/equipment?per_page=200&sort=name" : null);
  const mine = useApi<{ items: Iface[] }>(open ? `/api/equipment/${equipmentId}/interfaces` : null);
  const theirs = useApi<{ items: Iface[] }>(open && peer ? `/api/equipment/${peer}/interfaces` : null);
  const toast = useToast();
  const remove = async (url: string) => {
    if (!window.confirm("Remove this documented link? This cannot be undone.")) return;
    try { await api.del(url); toast("ok", "Removed."); reload(); rels.reload(); } catch (e) { toast("err", (e as ApiError).message); }
  };
  const eqOptions = (data && eqs.data?.items.filter((e) => e.id !== equipmentId).map((e) => [e.id, `${e.name} (${e.site.code})`] as [number, string])) ?? [];
  const ifOpts = (l?: Iface[]) => (l ?? []).map((i) => [i.id, `${i.name}${i.connections?.length ? " — cabled" : ""}`] as [number, string]);

  return (
    <>
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-sm font-semibold">Connections</h3>
        {admin && <button className="btn-primary" onClick={() => setOpen(true)}><Cable className="h-4 w-4" />Add connection</button>}
      </div>
      <div className="card mb-6">
        {!data?.items.length ? <Empty title="No documented connections" hint="Only connections entered by the Administrator are shown." /> : (
          <table className="w-full"><thead className="border-b border-line"><tr>
            <th className="th">Local interface</th><th className="th">Remote device</th><th className="th">Remote interface</th><th className="th">Kind</th>
            <th className="th">Technology</th><th className="th">Bandwidth</th><th className="th">Status</th><th className="th" /></tr></thead>
            <tbody className="divide-y divide-line/70">{data.items.map((c) => {
              const [me, other] = c.a.equipment.id === equipmentId ? [c.a, c.b] : [c.b, c.a];
              return (
                <tr key={c.id}>
                  <td className="td mono">{me.interface?.name ?? "—"}</td>
                  <td className="td"><Link className="hover:text-accent" to={`/equipment/${other.equipment.id}`}>{other.equipment.name}</Link> <span className="text-xs text-muted">{other.equipment.type}</span></td>
                  <td className="td mono">{other.interface?.name ?? "—"}</td>
                  <td className="td text-muted">{human(c.kind)}</td><td className="td">{human(c.technology)}</td>
                  <td className="td tabular-nums text-muted">{c.bandwidth_mbps ? `${c.bandwidth_mbps} Mbps` : "—"}</td>
                  <td className="td"><StatusBadge status={c.status} source={c.status_source} /></td>
                  <td className="td text-right">{admin && <button className="btn-ghost p-1.5 text-red-400" onClick={() => remove(`/api/connections/${c.id}`)}><Trash2 className="h-3.5 w-3.5" /></button>}</td>
                </tr>
              );
            })}</tbody></table>
        )}
      </div>

      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-sm font-semibold">Equipment relationships</h3>
        {admin && <button className="btn-secondary" onClick={() => setRelOpen(true)}><Plus className="h-4 w-4" />Relationship</button>}
      </div>
      <div className="card">
        {!rels.data?.length ? <Empty title="No relationships" hint="E.g. an ITN with UPLINK to its AGG, when there is no cabling record." /> : (
          <ul className="divide-y divide-line">{rels.data.map((r) => (
            <li key={r.id} className="flex items-center gap-3 px-4 py-2.5 text-sm">
              <Link to={`/equipment/${r.from.id}`} className="hover:text-accent">{r.from.name}</Link>
              <Pill value={r.relation_type} tone="blue" />
              <Link to={`/equipment/${r.to.id}`} className="hover:text-accent">{r.to.name}</Link>
              <span className="flex-1 text-muted">{r.description}</span>
              {admin && <button className="btn-ghost p-1.5 text-red-400" onClick={() => remove(`/api/relationships/${r.id}`)}><Trash2 className="h-3.5 w-3.5" /></button>}
            </li>))}</ul>
        )}
      </div>

      <ConnForm open={open} onClose={() => { setOpen(false); setPeer(""); }} equipmentId={equipmentId} eqOptions={eqOptions}
        myIfs={ifOpts(mine.data?.items)} theirIfs={ifOpts(theirs.data?.items)} onPeer={setPeer} onSaved={reload} />
      <FormModal open={relOpen} onClose={() => setRelOpen(false)} onSaved={() => rels.reload()} title="Add relationship" url="/api/relationships"
        initial={{ from_equipment_id: equipmentId, to_equipment_id: "", relation_type: "UPLINK", description: "" }}
        fields={[
          { k: "relation_type", label: "This device is…", type: "select", options: RELATIONSHIP_TYPES, required: true },
          { k: "to_equipment_id", label: "…of / to", type: "select", options: eqOptions, required: true },
          { k: "description", label: "Description" },
        ]} />
    </>
  );
}

function ConnForm({ open, onClose, equipmentId, eqOptions, myIfs, theirIfs, onPeer, onSaved }: {
  open: boolean; onClose: () => void; equipmentId: number; eqOptions: [number, string][]; myIfs: [number, string][];
  theirIfs: [number, string][]; onPeer: (id: string) => void; onSaved: () => void;
}) {
  const fields: FieldDef[] = [
    { k: "a_interface_id", label: "Local interface", type: "select", options: myIfs },
    { k: "b_equipment_id", label: "Remote equipment", type: "select", options: eqOptions, required: true },
    { k: "b_interface_id", label: "Remote interface", type: "select", options: theirIfs },
    { k: "kind", label: "Kind", type: "select", options: ["PHYSICAL", "LOGICAL"], required: true },
    { k: "technology", label: "Technology", type: "select", options: LINK_TECHNOLOGIES, required: true },
    { k: "bandwidth_mbps", label: "Bandwidth (Mbps)", type: "number" },
    { k: "description", label: "Description", span: true },
  ];
  return (
    <FormModal open={open} onClose={onClose} onSaved={onSaved} wide title="Add connection" url="/api/connections" fields={fields}
      initial={{ a_equipment_id: equipmentId, kind: "PHYSICAL", technology: "FIBER" }}
      onValues={(v) => onPeer(String(v.b_equipment_id ?? ""))} />
  );
}

/** Global port inventory page. */
export default function InterfacesPage() {
  useCrumbs([{ label: "Interfaces & Ports" }]);
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [params] = useSearchParams();
  const [st, setSt] = useState(params.get("allocation_status") ?? "");
  const [site, setSite] = useState(params.get("site_id") ?? "");
  const [page, setPage] = useState(1);
  const nav = useNavigate();
  const sites = useApi<{ id: number; code: string; name: string }[]>("/api/sites/options");
  const { data, error, loading, reload } = useApi<Page<Iface>>(`/api/interfaces${qs({ q: dq, allocation_status: st, site_id: site, page, per_page: 50 })}`);
  const { can } = useAuth();
  const admin = can("network.manage");
  const sel = useSelection((data?.items ?? []).map((i) => i.id));
  const bulk = useBulk("interfaces", () => { sel.clear(); reload(); });
  return (
    <>
      <PageHeader title="Interfaces & Ports" subtitle="Port availability across all equipment. Ports are added from each equipment page." />
      <div className="card">
        <div className="flex flex-wrap gap-2 border-b border-line p-3">
          <input className="input max-w-xs" placeholder="Interface, description or device…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
          <select className="input w-auto" value={site} onChange={(e) => { setSite(e.target.value); setPage(1); }}>
            <option value="">All sites</option>{sites.data?.map((s) => <option key={s.id} value={s.id}>{s.code} — {s.name}</option>)}
          </select>
          <select className="input w-auto" value={st} onChange={(e) => { setSt(e.target.value); setPage(1); }}>
            <option value="">All allocation states</option>{ALLOCATION_STATUSES.map((s) => <option key={s} value={s}>{human(s)}</option>)}
          </select>
        </div>
        {admin && <IfBulkBar sel={sel} bulk={bulk} total={data?.total ?? 0} pageCount={data?.items.length ?? 0}
          fetchAll={() => fetchAllIds(`/api/interfaces${qs({ q: dq, allocation_status: st, site_id: site })}`)} />}
        {error ? <div className="p-4"><ErrorBox error={error} onRetry={reload} /></div> : loading && !data ? <Loading /> : !data?.items.length ? <Empty title="No interfaces found" /> : (
          <table className="w-full"><thead className="border-b border-line"><tr>
            {admin && <th className="th w-8"><SelectAllBox s={sel} /></th>}
            <th className="th">Equipment</th><th className="th">Interface</th><th className="th">Type</th><th className="th">Allocation</th><th className="th">Connected to</th><th className="th">Client</th><th className="th">Description</th></tr></thead>
            <tbody className="divide-y divide-line/70">{data.items.map((i) => (
              <tr key={i.id} className={cx("cursor-pointer hover:bg-panel2/60", sel.has(i.id) && "bg-accent/10")} onClick={() => nav(`/equipment/${i.equipment.id}?tab=interfaces`)}>
                {admin && <td className="td"><RowBox s={sel} id={i.id} /></td>}
                <td className="td">{i.equipment.name} <span className="text-xs text-muted">{i.equipment.type}</span></td>
                <td className="td mono">{i.name}</td><td className="td text-muted">{human(i.if_type)}</td>
                <td className="td"><Pill value={i.allocation_status} /></td>
                <td className="td text-muted">{i.connections?.map((c) => `${c.equipment.name}${c.interface ? " " + c.interface.name : ""}`).join(", ") || "—"}</td>
                <td className="td">{i.client?.name ?? "—"}</td><td className="td max-w-[240px] truncate text-muted">{i.description}</td>
              </tr>))}</tbody></table>
        )}
        {data && <Pagination page={data.page} pages={data.pages} total={data.total} onPage={setPage} />}
      </div>
    </>
  );
}

function IfBulkBar({ sel, bulk, total, pageCount, fetchAll, onDelete }: {
  sel: Selection; bulk: ReturnType<typeof useBulk>; total: number; pageCount?: number; fetchAll?: () => Promise<number[]>; onDelete?: () => void;
}) {
  const ids = () => [...sel.selected];
  return (
    <SelectionBar s={sel} total={total} pageCount={pageCount ?? total} fetchAll={fetchAll} busy={bulk.busy}>
      <BulkSelect label="Set allocation" options={[["FREE", "Free"], ["OUT_OF_SERVICE", "Out of service"], ["NEEDS_VALIDATION", "Needs validation"]]}
        onPick={(v) => bulk.run("allocation", ids(), { value: v }, `Allocation set to ${human(v)}`)} />
      <BulkSelect label="Admin status" options={[["UP", "Up"], ["DOWN", "Down"]]} onPick={(v) => bulk.run("admin_status", ids(), { value: v }, `Admin ${v}`)} />
      <BulkSelect label="Oper. status" options={OP_STATUSES.map((x) => [x, human(x)])} onPick={(v) => bulk.run("status", ids(), { value: v }, `Status set to ${human(v)}`)} />
      {onDelete && <button className="btn-secondary py-1 text-xs text-red-400" onClick={onDelete}>Delete</button>}
    </SelectionBar>
  );
}
