import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AlertTriangle, Plus, Trash2 } from "lucide-react";
import { api, ApiError, qs } from "../lib/api";
import { useApi, useDebounced } from "../lib/hooks";
import { useAuth } from "../lib/auth";
import type { IP, Page, Subnet } from "../lib/types";
import { useCrumbs } from "../components/Layout";
import { Bar, Confirm, cx, Empty, ErrorBox, KV, Loading, PageHeader, Pagination, Pill, stateHex, Tabs, useToast } from "../components/ui";
import { FormModal, type FieldDef } from "../components/FormModal";
import { ActivityList } from "../components/shared";
import { BulkSelect, fetchAllIds, RowBox, SelectAllBox, SelectionBar, useBulk, useSelection, type Selection } from "../components/Bulk";

const PURPOSES = ["MANAGEMENT", "CLIENT_POOL", "P2P", "LOOPBACK", "SERVICES", "OTHER"];

function useSiteOptions(enabled = true) {
  const s = useApi<{ id: number; code: string; name: string }[]>(enabled ? "/api/sites/options" : null);
  return (s.data ?? []).map((x) => [x.id, `${x.code} — ${x.name}`] as [number, string]);
}

function subnetFields(sites: [number, string][], editing: boolean): FieldDef[] {
  return [
    { k: "cidr", label: "Network (CIDR)", type: "mono", required: true, disabled: editing, placeholder: "10.10.0.0/24" },
    { k: "network_domain", label: "Network domain / VRF", type: "mono", disabled: editing, hint: "Addresses are unique per domain. Default GLOBAL." },
    { k: "name", label: "Name" },
    { k: "purpose", label: "Purpose", type: "select", options: PURPOSES },
    { k: "gateway", label: "Gateway", type: "mono" },
    { k: "site_id", label: "Site", type: "select", options: sites },
    { k: "is_pool", label: "Client pool", type: "checkbox", placeholder: "Offer this subnet for client access requests" },
    { k: "description", label: "Description", span: true },
  ];
}

export default function IpamPage() {
  useCrumbs([{ label: "IP Address Management" }]);
  const { can } = useAuth();
  const admin = can("network.manage");
  const [tab, setTab] = useState<"subnets" | "addresses" | "conflicts">("subnets");
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [domain, setDomain] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<"subnet" | "ip" | null>(null);
  const nav = useNavigate();
  const sites = useSiteOptions(open === "subnet");
  const domains = useApi<string[]>("/api/subnets/domains");
  const subnets = useApi<Page<Subnet>>(tab === "subnets" ? `/api/subnets${qs({ q: dq, network_domain: domain, page, per_page: 50 })}` : null);
  const ips = useApi<Page<IP>>(tab === "addresses" ? `/api/ip-addresses${qs({ q: dq, page, per_page: 50 })}` : null);
  const ipSel = useSelection((ips.data?.items ?? []).map((a) => a.id));
  const conflicts = useApi<{ kind: string; address: string; domain: string; message: string; equipment_id?: number }[]>(tab === "conflicts" ? "/api/ipam/conflicts" : null);

  return (
    <>
      <PageHeader title="IP Address Management" subtitle="Subnets, pools and recorded addresses. Duplicates are rejected per network domain."
        actions={admin && <>
          <button className="btn-secondary" onClick={() => setOpen("ip")}><Plus className="h-4 w-4" />IP address</button>
          <button className="btn-primary" onClick={() => setOpen("subnet")}><Plus className="h-4 w-4" />Subnet</button></>} />
      <Tabs value={tab} onChange={(t) => { setTab(t); setPage(1); }} tabs={[{ id: "subnets", label: "Subnets" }, { id: "addresses", label: "Addresses" }, { id: "conflicts", label: "Data quality" }]} />
      {tab !== "conflicts" && (
        <div className="mb-3 flex gap-2">
          <input className="input max-w-xs" placeholder={tab === "subnets" ? "CIDR, name…" : "Address, DNS, device…"} value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
          {tab === "subnets" && <select className="input w-auto" value={domain} onChange={(e) => setDomain(e.target.value)}>
            <option value="">All domains</option>{domains.data?.map((d) => <option key={d}>{d}</option>)}</select>}
        </div>
      )}

      {tab === "subnets" && (
        <div className="card">
          {subnets.error ? <div className="p-4"><ErrorBox error={subnets.error} /></div> : !subnets.data ? <Loading /> : !subnets.data.items.length ? <Empty title="No subnets" hint="Define subnets and pools to start managing IP space." /> : (
            <table className="w-full"><thead className="border-b border-line"><tr>
              <th className="th">Subnet</th><th className="th">Domain</th><th className="th">Name</th><th className="th">Purpose</th><th className="th">Site</th>
              <th className="th w-56">Utilisation</th><th className="th text-right">Free</th></tr></thead>
              <tbody className="divide-y divide-line/70">{subnets.data.items.map((s) => (
                <tr key={s.id} className="cursor-pointer hover:bg-panel2/60" onClick={() => nav(`/ipam/subnets/${s.id}`)}>
                  <td className="td mono font-medium">{s.parent_id && <span className="text-muted">└ </span>}{s.cidr}{s.is_pool && <span className="ml-2"><Pill value="POOL" tone="blue" /></span>}</td>
                  <td className="td mono text-muted">{s.network_domain}</td><td className="td">{s.name}</td>
                  <td className="td text-muted">{s.purpose?.replace(/_/g, " ").toLowerCase()}</td><td className="td mono">{s.site?.code}</td>
                  <td className="td"><div className="flex items-center gap-2"><Bar pct={s.utilisation ?? 0} /><span className="w-24 text-right text-xs tabular-nums text-muted">{s.used}/{s.size_label} · {s.utilisation}%</span></div></td>
                  <td className="td text-right tabular-nums">{s.free ?? "—"}</td>
                </tr>))}</tbody></table>
          )}
          {subnets.data && <Pagination page={subnets.data.page} pages={subnets.data.pages} total={subnets.data.total} onPage={setPage} />}
        </div>
      )}
      {tab === "addresses" && <div className="card">
        {admin && <IpBulkBar sel={ipSel} onDone={() => ips.reload()} total={ips.data?.total ?? 0} pageCount={ips.data?.items.length ?? 0}
          fetchAll={() => fetchAllIds(`/api/ip-addresses${qs({ q: dq })}`)} />}
        {!ips.data ? <Loading /> : <IpTable items={ips.data.items} sel={admin ? ipSel : undefined} />}{ips.data && <Pagination page={ips.data.page} pages={ips.data.pages} total={ips.data.total} onPage={setPage} />}</div>}
      {tab === "conflicts" && (
        <div className="card">
          {!conflicts.data ? <Loading /> : !conflicts.data.length ? <Empty title="No findings" hint="Every recorded address is inside a subnet and management IPs are consistent." /> : (
            <ul className="divide-y divide-line">{conflicts.data.map((c, i) => (
              <li key={i} className="flex items-center gap-3 px-4 py-3 text-sm"><AlertTriangle className="h-4 w-4 text-amber-500" />
                <span className="mono">{c.domain} {c.address}</span><span className="flex-1 text-muted">{c.message}</span>
                {c.equipment_id && <Link className="text-accent" to={`/equipment/${c.equipment_id}`}>Open device</Link>}</li>))}</ul>
          )}
        </div>
      )}

      <FormModal open={open === "subnet"} onClose={() => setOpen(null)} onSaved={(s: Subnet) => nav(`/ipam/subnets/${s.id}`)} wide title="New subnet"
        url="/api/subnets" initial={{ network_domain: "GLOBAL", is_pool: false }} fields={subnetFields(sites, false)} />
      <IpForm open={open === "ip"} onClose={() => setOpen(null)} onSaved={() => ips.reload()} />
    </>
  );
}

export function IpTable({ items, onDelete, sel }: { items: IP[]; onDelete?: (ip: IP) => void; sel?: Selection }) {
  if (!items.length) return <Empty title="No addresses recorded" />;
  return (
    <table className="w-full"><thead className="border-b border-line"><tr>
      {sel && <th className="th w-8"><SelectAllBox s={sel} /></th>}
      <th className="th">Address</th><th className="th">Domain</th><th className="th">Status</th><th className="th">Assigned to</th><th className="th">Role</th><th className="th">DNS / description</th>{onDelete && <th className="th" />}</tr></thead>
      <tbody className="divide-y divide-line/70">{items.map((a) => (
        <tr key={a.id} className={cx(sel?.has(a.id) && "bg-accent/10")}>
          {sel && <td className="td"><RowBox s={sel} id={a.id} /></td>}
          <td className="td mono font-medium">{a.address}</td><td className="td mono text-muted">{a.network_domain}</td>
          <td className="td"><Pill value={a.status} /></td>
          <td className="td">{a.equipment ? <Link className="hover:text-accent" to={`/equipment/${a.equipment.id}`}>{a.equipment.name}{a.interface && <span className="mono text-muted"> {a.interface.name}</span>}</Link>
            : a.client ? <Link className="hover:text-accent" to={`/clients/${a.client.id}`}>{a.client.name}</Link>
            : a.reservation_id ? <Link className="text-amber-500" to={`/reservations/${a.reservation_id}`}>held by reservation</Link> : "—"}</td>
          <td className="td text-muted">{a.role}</td><td className="td text-muted">{a.dns_name ?? a.description}</td>
          {onDelete && <td className="td text-right">{!a.reservation_id && !a.client_access_id && <button className="btn-ghost p-1.5 text-red-400" onClick={() => onDelete(a)}><Trash2 className="h-3.5 w-3.5" /></button>}</td>}
        </tr>))}</tbody></table>
  );
}

function IpForm({ open, onClose, onSaved, initial }: { open: boolean; onClose: () => void; onSaved: () => void; initial?: Record<string, unknown> }) {
  const [eq, setEq] = useState("");
  const eqs = useApi<Page<{ id: number; name: string }>>(open ? "/api/equipment?per_page=200" : null);
  const ifs = useApi<{ items: { id: number; name: string }[] }>(open && eq ? `/api/equipment/${eq}/interfaces` : null);
  return (
    <FormModal open={open} onClose={onClose} onSaved={onSaved} wide title="Record IP address" url="/api/ip-addresses"
      initial={initial ?? { network_domain: "GLOBAL", status: "ASSIGNED" }} onValues={(v) => setEq(String(v.equipment_id ?? ""))}
      fields={[
        { k: "address", label: "Address", type: "mono", required: true },
        { k: "network_domain", label: "Network domain / VRF", type: "mono" },
        { k: "status", label: "Status", type: "select", options: ["ASSIGNED", "RESERVED", "DEPRECATED", "NEEDS_VALIDATION"] },
        { k: "role", label: "Role", type: "select", options: ["PRIMARY", "LOOPBACK", "GATEWAY", "P2P", "VIP", "OTHER"] },
        { k: "equipment_id", label: "Equipment", type: "select", options: (eqs.data?.items ?? []).map((e) => [e.id, e.name]) },
        { k: "interface_id", label: "Interface", type: "select", options: (ifs.data?.items ?? []).map((i) => [i.id, i.name]) },
        { k: "dns_name", label: "DNS name", type: "mono" }, { k: "description", label: "Description" },
      ]} />
  );
}

export function SubnetDetail() {
  const id = Number(useParams().id);
  const { data: s, error, reload } = useApi<Subnet & { addresses: IP[]; grid: { address: string; state: string; id: number | null }[] | null; children: Subnet[]; next_free: string[] }>(`/api/subnets/${id}`);
  const { can } = useAuth();
  const admin = can("network.manage");
  const [edit, setEdit] = useState(false);
  const [addIp, setAddIp] = useState<string | null>(null);
  const [del, setDel] = useState<IP | "subnet" | null>(null);
  const [tab, setTab] = useState<"map" | "list" | "activity">("map");
  const subSel = useSelection((s?.addresses ?? []).map((a) => a.id));
  const sites = useSiteOptions(edit);
  const toast = useToast();
  const nav = useNavigate();
  useCrumbs([{ label: "IP Address Management", to: "/ipam" }, { label: s?.cidr ?? "…" }]);
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!s) return <Loading />;
  const remove = async () => {
    try {
      if (del === "subnet") { await api.del(`/api/subnets/${s.id}`); toast("ok", "Subnet deleted."); nav("/ipam"); return; }
      await api.del(`/api/ip-addresses/${(del as IP).id}`); toast("ok", "Address removed."); reload();
    } catch (e) { toast("err", (e as ApiError).message); } finally { setDel(null); }
  };
  return (
    <>
      <PageHeader title={s.cidr} subtitle={<>{s.network_domain} · {s.name ?? "unnamed"}{s.is_pool && " · client pool"}</>}
        actions={admin && <>
          <button className="btn-secondary" onClick={() => setEdit(true)}>Edit</button>
          <button className="btn-secondary text-red-400" onClick={() => setDel("subnet")}>Delete</button>
          <button className="btn-primary" onClick={() => setAddIp(s.next_free[0] ?? "")}><Plus className="h-4 w-4" />Record address</button></>} />
      <div className="mb-4 grid gap-4 lg:grid-cols-3">
        <div className="card p-4 lg:col-span-2"><dl className="grid gap-x-8 md:grid-cols-2">
          <div><KV label="Purpose" value={s.purpose} /><KV label="Gateway" value={s.gateway} mono /><KV label="Site" value={s.site?.code} /></div>
          <div><KV label="Usable" value={s.size_label} /><KV label="Used" value={`${s.used} (${s.utilisation}%)`} /><KV label="Next free" value={s.next_free.slice(0, 3).join(", ")} mono /></div>
        </dl><div className="mt-3"><Bar pct={s.utilisation ?? 0} /></div></div>
        <div className="card p-4"><h3 className="mb-2 text-sm font-semibold">Child subnets</h3>
          {s.children.length ? s.children.map((c) => <Link key={c.id} to={`/ipam/subnets/${c.id}`} className="block py-1 mono hover:text-accent">{c.cidr} <span className="text-muted">{c.name}</span></Link>) : <div className="text-sm text-muted">None</div>}
          {s.parent_id && <Link className="mt-3 block text-xs text-accent" to={`/ipam/subnets/${s.parent_id}`}>↑ Parent subnet</Link>}</div>
      </div>
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "map", label: "Address map", disabled: s.grid ? undefined : "Shown for IPv4 subnets up to /22" }, { id: "list", label: "Recorded addresses", count: s.addresses.length }, { id: "activity", label: "Activity" }]} />
      {tab === "map" && s.grid && (
        <div className="card p-3">
          <div className="grid gap-[3px]" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(34px, 1fr))" }}>
            {s.grid.map((g) => (
              <button key={g.address} title={`${g.address} — ${g.state.replace(/_/g, " ").toLowerCase()}`}
                onClick={() => admin && g.state === "FREE" && setAddIp(g.address)}
                className={cx("h-7 rounded-sm text-[9px] font-mono", g.state === "FREE" ? "border border-line hover:border-accent" : "")}
                style={g.state === "FREE" ? undefined : { background: `${stateHex(g.state)}55` }}>{g.address.split(".").pop()}</button>
            ))}
          </div>
          <div className="mt-3 flex flex-wrap gap-3 text-[11px] text-muted">{["FREE", "ASSIGNED", "RESERVED", "NEEDS_VALIDATION", "GATEWAY", "NETWORK"].map((k) => <span key={k} className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm border border-line" style={k === "FREE" ? undefined : { background: stateHex(k) }} />{k.replace(/_/g, " ").toLowerCase()}</span>)}
            {admin && <span>· click a free address to record it</span>}</div>
        </div>
      )}
      {tab === "list" && <div className="card">
        {admin && <IpBulkBar sel={subSel} onDone={reload} total={s.addresses.length} pageCount={s.addresses.length} />}
        <IpTable items={s.addresses} onDelete={admin ? (a) => setDel(a) : undefined} sel={admin ? subSel : undefined} /></div>}
      {tab === "activity" && <ActivityList entityType="subnet" entityId={s.id} />}
      <FormModal open={edit} onClose={() => setEdit(false)} onSaved={reload} wide title={`Edit ${s.cidr}`} url={`/api/subnets/${s.id}`} method="put"
        initial={{ ...s, site_id: s.site?.id ?? "" }} fields={subnetFields(sites, true)} transform={(b) => { const { cidr: _c, network_domain: _d, ...rest } = b; void _c; void _d; return rest; }} />
      <IpForm open={addIp !== null} onClose={() => setAddIp(null)} onSaved={reload} initial={{ address: addIp, network_domain: s.network_domain, status: "ASSIGNED" }} />
      <Confirm open={!!del} onClose={() => setDel(null)} onConfirm={remove} title={del === "subnet" ? `Delete ${s.cidr}?` : `Remove ${(del as IP)?.address}?`}
        message={del === "subnet" ? "Subnets with recorded addresses cannot be deleted." : "The address record is removed (kept in the audit log)."} />
    </>
  );
}

export function IpBulkBar({ sel, onDone, total, pageCount, fetchAll }: { sel: Selection; onDone: () => void; total: number; pageCount: number; fetchAll?: () => Promise<number[]> }) {
  const bulk = useBulk("ip_addresses", () => { sel.clear(); onDone(); });
  const [del, setDel] = useState(false);
  return (<>
    <SelectionBar s={sel} total={total} pageCount={pageCount} fetchAll={fetchAll} busy={bulk.busy}>
      <BulkSelect label="Set status" options={[["ASSIGNED", "Assigned"], ["RESERVED", "Reserved"], ["DEPRECATED", "Deprecated"], ["NEEDS_VALIDATION", "Needs validation"]]}
        onPick={(v) => bulk.run("status", [...sel.selected], { value: v }, `Status set to ${v.toLowerCase().replace("_", " ")}`)} />
      <button className="btn-secondary py-1 text-xs text-red-400" onClick={() => setDel(true)}>Delete</button>
    </SelectionBar>
    <Confirm open={del} onClose={() => setDel(false)} title={`Remove ${sel.count} address record(s)?`}
      message="Addresses held by a reservation or used by an active client access are skipped and reported."
      onConfirm={async () => { setDel(false); await bulk.run("delete", [...sel.selected], {}, "Removed"); }} />
  </>);
}
