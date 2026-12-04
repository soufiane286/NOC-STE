import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { api, ApiError, qs } from "../lib/api";
import { useApi, useDebounced } from "../lib/hooks";
import { useAuth } from "../lib/auth";
import { SCOPE_TYPES, VLAN_STATUSES, type Page, type Scope, type Vlan } from "../lib/types";
import { useCrumbs } from "../components/Layout";
import { Bar, Confirm, cx, Empty, ErrorBox, human, Loading, PageHeader, Pagination, Pill, stateHex, useToast } from "../components/ui";
import { FormModal, type FieldDef } from "../components/FormModal";

const SCOPE_HELP: Record<string, string> = {
  SITE: "VLAN IDs are unique within one site.",
  EQUIPMENT: "VLAN IDs are unique on one device (e.g. a switch).",
  PE: "VLAN IDs are unique under one PE — applies to devices documented as connected to it.",
  DOMAIN: "One VLAN space shared by several sites of an isolated network domain.",
  CUSTOM: "A custom group of sites sharing one VLAN space.",
};

function useScopeFields(enabled: boolean): FieldDef[] {
  const sites = useApi<{ id: number; code: string; name: string }[]>(enabled ? "/api/sites/options" : null);
  const eqs = useApi<Page<{ id: number; name: string; equipment_type: { code: string } }>>(enabled ? "/api/equipment?per_page=200" : null);
  const siteOpts = (sites.data ?? []).map((s) => [s.id, `${s.code} — ${s.name}`] as [number, string]);
  return [
    { k: "name", label: "Scope name", required: true },
    { k: "scope_type", label: "Scope type", type: "select", options: SCOPE_TYPES, required: true },
    { k: "site_id", label: "Site", type: "select", options: siteOpts, show: (v) => v.scope_type === "SITE", required: true },
    { k: "equipment_id", label: "Equipment", type: "select", required: true, show: (v) => v.scope_type === "EQUIPMENT" || v.scope_type === "PE",
      options: (eqs.data?.items ?? []).map((e) => [e.id, `${e.name} (${e.equipment_type.code})`]) },
    { k: "network_domain", label: "Network domain", type: "mono", show: (v) => v.scope_type === "DOMAIN", required: true },
    { k: "member_site_ids", label: "Member sites", type: "multiselect", options: siteOpts, show: (v) => v.scope_type === "DOMAIN" || v.scope_type === "CUSTOM", span: true },
    { k: "reuse_policy", label: "Reuse policy", type: "select", options: [["EXCLUSIVE", "Exclusive — one client per VLAN"], ["SHARED", "Shared — several accesses may use a VLAN (e.g. VPLS)"]], required: true },
    { k: "description", label: "Description", span: true },
  ];
}

export default function VlansPage() {
  useCrumbs([{ label: "VLAN Management" }]);
  const { can } = useAuth();
  const admin = can("network.manage");
  const { data, error, loading, reload } = useApi<Scope[]>("/api/vlan-scopes");
  const [open, setOpen] = useState(false);
  const fields = useScopeFields(open);
  const nav = useNavigate();
  return (
    <>
      <PageHeader title="VLAN Management" subtitle="VLAN IDs are checked for conflicts inside their allocation scope, so the same ID may be reused in isolated scopes."
        actions={admin && <button className="btn-primary" onClick={() => setOpen(true)}><Plus className="h-4 w-4" />New scope</button>} />
      {error ? <ErrorBox error={error} onRetry={reload} /> : loading && !data ? <Loading /> : !data?.length ? (
        <div className="card"><Empty title="No VLAN scopes" hint="Create an allocation scope (site, equipment, PE or shared domain), then define VLAN pools in it." /></div>
      ) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {data.map((s) => {
            const c = s.counts ?? {};
            const total = Object.values(c).reduce((a, b) => a + b, 0);
            const used = (c.RESERVED ?? 0) + (c.ASSIGNED ?? 0);
            return (
              <Link key={s.id} to={`/vlans/${s.id}`} className="card p-4 hover:border-accent/60">
                <div className="flex items-start justify-between gap-2">
                  <div><div className="font-medium">{s.name}</div>
                    <div className="text-xs text-muted">{human(s.scope_type)} · {s.site?.code ?? s.equipment?.name ?? s.network_domain ?? s.member_sites.map((m) => m.code).join(", ")}</div></div>
                  <Pill value={s.reuse_policy} tone={s.reuse_policy === "SHARED" ? "violet" : "gray"} />
                </div>
                <div className="mt-3"><Bar pct={total ? (100 * used) / total : 0} /></div>
                <div className="mt-2 flex flex-wrap gap-x-3 text-xs text-muted">
                  <span>{total} VLANs</span><span className="text-emerald-500">{c.AVAILABLE ?? 0} available</span><span>{c.ASSIGNED ?? 0} assigned</span>
                  {(c.RESERVED ?? 0) > 0 && <span className="text-amber-500">{c.RESERVED} reserved</span>}
                  {(c.NEEDS_VALIDATION ?? 0) > 0 && <span className="text-violet-400">{c.NEEDS_VALIDATION} to validate</span>}
                </div>
              </Link>
            );
          })}
        </div>
      )}
      <FormModal open={open} onClose={() => setOpen(false)} onSaved={(s: Scope) => nav(`/vlans/${s.id}`)} wide title="New VLAN scope" url="/api/vlan-scopes"
        initial={{ scope_type: "SITE", reuse_policy: "EXCLUSIVE", member_site_ids: [] }} fields={fields}
        intro={<>Scope types: {Object.entries(SCOPE_HELP).map(([k, v]) => <div key={k}><b>{human(k)}</b> — {v}</div>)}</>} />
    </>
  );
}

export function ScopeDetail() {
  const id = Number(useParams().id);
  const { can } = useAuth();
  const admin = can("network.manage");
  const scopes = useApi<Scope[]>("/api/vlan-scopes");
  const scope = scopes.data?.find((s) => s.id === id);
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [page, setPage] = useState(1);
  const { data, reload } = useApi<Page<Vlan>>(`/api/vlans${qs({ scope_id: id, status, q: dq, page, per_page: 100 })}`);
  const [modal, setModal] = useState<"pool" | "vlan" | "edit" | "delete" | null>(null);
  const [editVlan, setEditVlan] = useState<Vlan | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const fields = useScopeFields(modal === "edit");
  const toast = useToast();
  const nav = useNavigate();
  useCrumbs([{ label: "VLAN Management", to: "/vlans" }, { label: scope?.name ?? "…" }]);
  if (scopes.error) return <ErrorBox error={scopes.error} />;
  if (!scope) return <Loading />;
  const refresh = () => { reload(); scopes.reload(); setSelected(new Set()); };

  const bulk = async (st: string) => {
    try {
      const r = await api.post<{ changed: number; skipped: number[] }>("/api/vlans/bulk-status", { ids: [...selected], status: st });
      toast("ok", `${r.changed} VLAN(s) updated${r.skipped.length ? `; ${r.skipped.length} held/assigned skipped` : ""}.`); refresh();
    } catch (e) { toast("err", (e as ApiError).message); }
  };
  const delPool = async (pid: number) => {
    if (!window.confirm("Delete this pool and its never-assigned VLAN records?")) return;
    try { await api.del(`/api/vlan-pools/${pid}`); toast("ok", "Pool deleted."); refresh(); } catch (e) { toast("err", (e as ApiError).message); }
  };
  const delScope = async () => {
    try { await api.del(`/api/vlan-scopes/${scope.id}`); toast("ok", "Scope deleted."); nav("/vlans"); } catch (e) { toast("err", (e as ApiError).message); setModal(null); }
  };

  return (
    <>
      <PageHeader title={scope.name}
        subtitle={<>{human(scope.scope_type)} scope · {scope.reuse_policy.toLowerCase()} reuse · {scope.site?.name ?? scope.equipment?.name ?? scope.network_domain ?? ""} {scope.member_sites.length > 0 && `· sites ${scope.member_sites.map((m) => m.code).join(", ")}`}</>}
        actions={admin && <>
          <button className="btn-secondary" onClick={() => setModal("edit")}><Pencil className="h-4 w-4" />Edit</button>
          <button className="btn-secondary text-red-400" onClick={() => setModal("delete")}><Trash2 className="h-4 w-4" /></button>
          <button className="btn-secondary" onClick={() => setModal("vlan")}><Plus className="h-4 w-4" />VLAN</button>
          <button className="btn-primary" onClick={() => setModal("pool")}><Plus className="h-4 w-4" />Pool / range</button></>} />

      <div className="mb-4 flex flex-wrap gap-2">
        {scope.pools?.map((p) => (
          <span key={p.id} className="flex items-center gap-2 rounded-md border border-line bg-panel px-3 py-1.5 text-sm">
            <b>{p.name}</b><span className="mono text-muted">{p.range_start}–{p.range_end}</span>{p.purpose && <span className="text-xs text-muted">{p.purpose}</span>}
            {admin && <button className="text-red-400" onClick={() => delPool(p.id)}><Trash2 className="h-3.5 w-3.5" /></button>}
          </span>
        ))}
      </div>

      <div className="card">
        <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
          <input className="input max-w-[200px]" placeholder="VLAN ID or name" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
          <div className="flex flex-wrap gap-1">
            <button onClick={() => setStatus("")} className={cx("rounded-md border px-2.5 py-1 text-xs", !status ? "border-accent bg-accent/10" : "border-line")}>All</button>
            {VLAN_STATUSES.map((s) => <button key={s} onClick={() => { setStatus(s); setPage(1); }} className={cx("flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs", status === s ? "border-accent bg-accent/10" : "border-line")}>
              <span className="h-2 w-2 rounded-sm" style={{ background: stateHex(s) }} />{human(s)} <span className="text-muted">{scope.counts?.[s] ?? 0}</span></button>)}
          </div>
          {admin && selected.size > 0 && <div className="ml-auto flex gap-1.5 text-xs">
            <span className="self-center text-muted">{selected.size} selected:</span>
            <button className="btn-secondary py-1 text-xs" onClick={() => bulk("AVAILABLE")}>Mark validated / available</button>
            <button className="btn-secondary py-1 text-xs" onClick={() => bulk("OUT_OF_SERVICE")}>Out of service</button>
            <button className="btn-secondary py-1 text-xs" onClick={() => bulk("NEEDS_VALIDATION")}>Needs validation</button></div>}
        </div>
        {!data ? <Loading /> : !data.items.length ? <Empty title="No VLANs" hint="Add a pool to create a range of VLAN records." /> : (
          <table className="w-full"><thead className="border-b border-line"><tr>
            {admin && <th className="th w-8"><input type="checkbox" checked={selected.size === data.items.length} onChange={(e) => setSelected(e.target.checked ? new Set(data.items.map((v) => v.id)) : new Set())} /></th>}
            <th className="th">VLAN</th><th className="th">Name</th><th className="th">Status</th><th className="th">Clients</th><th className="th">Description</th><th className="th" /></tr></thead>
            <tbody className="divide-y divide-line/70">{data.items.map((v) => (
              <tr key={v.id}>
                {admin && <td className="td"><input type="checkbox" checked={selected.has(v.id)} onChange={(e) => { const n = new Set(selected); if (e.target.checked) n.add(v.id); else n.delete(v.id); setSelected(n); }} /></td>}
                <td className="td mono font-medium">{v.vlan_id}</td><td className="td">{v.name}</td>
                <td className="td"><Pill value={v.status} />{v.held_by_reservation_id && <Link className="ml-1 text-[11px] text-accent" to={`/reservations/${v.held_by_reservation_id}`}>hold</Link>}</td>
                <td className="td">{v.clients?.map((c) => <Link key={c.access_id} className="mr-2 hover:text-accent" to={`/clients/${c.client_id}`}>{c.client}</Link>)}</td>
                <td className="td text-muted">{v.description}</td>
                <td className="td text-right">{admin && <button className="btn-ghost p-1.5" onClick={() => setEditVlan(v)}><Pencil className="h-3.5 w-3.5" /></button>}</td>
              </tr>))}</tbody></table>
        )}
        {data && <Pagination page={data.page} pages={data.pages} total={data.total} onPage={setPage} />}
      </div>

      <FormModal open={modal === "pool"} onClose={() => setModal(null)} onSaved={refresh} title="Add VLAN pool" url={`/api/vlan-scopes/${id}/pools`}
        intro="Creates one inventory record per VLAN ID in the range. IDs that already exist in this scope are skipped."
        initial={{ name: "", range_start: "", range_end: "", initial_status: "AVAILABLE" }}
        fields={[{ k: "name", label: "Pool name", required: true }, { k: "range_start", label: "First VLAN", type: "number", required: true },
          { k: "range_end", label: "Last VLAN", type: "number", required: true }, { k: "purpose", label: "Purpose" },
          { k: "initial_status", label: "Initial status", type: "select", options: ["AVAILABLE", "NEEDS_VALIDATION"], hint: "Choose NEEDS_VALIDATION if the network may already use some of these IDs." }]} />
      <FormModal open={modal === "vlan"} onClose={() => setModal(null)} onSaved={refresh} title="Add VLAN" url={`/api/vlan-scopes/${id}/vlans`}
        initial={{ status: "AVAILABLE" }} fields={[{ k: "vlan_id", label: "VLAN ID", type: "number", required: true }, { k: "name", label: "Name" },
          { k: "status", label: "Status", type: "select", options: ["AVAILABLE", "OUT_OF_SERVICE", "NEEDS_VALIDATION"] }, { k: "description", label: "Description" }]} />
      <FormModal open={!!editVlan} onClose={() => setEditVlan(null)} onSaved={refresh} title={`VLAN ${editVlan?.vlan_id}`} url={`/api/vlans/${editVlan?.id}`} method="put"
        initial={{ name: editVlan?.name ?? "", status: editVlan?.status, description: editVlan?.description ?? "" }}
        fields={[{ k: "name", label: "Name" }, { k: "status", label: "Status", type: "select", disabled: ["RESERVED", "ASSIGNED"].includes(editVlan?.status ?? ""),
          options: ["AVAILABLE", "OUT_OF_SERVICE", "NEEDS_VALIDATION"], hint: "Held or assigned VLANs change status only through the client workflow." }, { k: "description", label: "Description" }]}
        transform={(b) => ["RESERVED", "ASSIGNED"].includes(String(b.status)) ? { ...b, status: null } : b} />
      <FormModal open={modal === "edit"} onClose={() => setModal(null)} onSaved={refresh} wide title={`Edit ${scope.name}`} url={`/api/vlan-scopes/${id}`} method="put"
        initial={{ ...scope, site_id: scope.site?.id ?? "", equipment_id: scope.equipment?.id ?? "", member_site_ids: scope.member_sites.map((m) => m.id) }} fields={fields} />
      <Confirm open={modal === "delete"} onClose={() => setModal(null)} onConfirm={delScope} title={`Delete ${scope.name}?`} message="Only empty scopes can be deleted." />
    </>
  );
}
