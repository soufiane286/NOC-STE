import { Fragment, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ArrowRight, GitBranch, Pencil, Plus, Route, Share2, XCircle } from "lucide-react";
import { qs } from "../lib/api";
import { useApi, useDebounced } from "../lib/hooks";
import { useAuth } from "../lib/auth";
import { SERVICE_STATUSES, SERVICE_TYPES, type Access, type Client, type Iface, type Page, type Reservation, type Scope, type Service, type Subnet, type Vlan, type OpStatus } from "../lib/types";
import { useCrumbs } from "../components/Layout";
import { cx, Empty, ErrorBox, fmtDate, human, KV, Loading, PageHeader, Pagination, Pill, StatusBadge, Tabs } from "../components/ui";
import { FormModal, type FieldDef } from "../components/FormModal";
import { ActivityList } from "../components/shared";
import { RowBox, SelectAllBox, type Selection } from "../components/Bulk";

function clientFields(sites: [number, string][]): FieldDef[] {
  return [
    { k: "name", label: "Client name", required: true }, { k: "reference", label: "Client reference", type: "mono", required: true },
    { k: "contact_name", label: "Contact name" }, { k: "contact_phone", label: "Contact phone" }, { k: "contact_email", label: "Contact e-mail" },
    { k: "site_id", label: "Main site", type: "select", options: sites }, { k: "address", label: "Address", span: true },
    { k: "technical_description", label: "Technical description", type: "textarea", span: true },
  ];
}

export default function ClientsPage() {
  useCrumbs([{ label: "Clients & Services" }]);
  const { can } = useAuth();
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [sp] = useSearchParams();
  const [type, setType] = useState(sp.get("service_type") ?? "");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState(false);
  const nav = useNavigate();
  const sites = useApi<{ id: number; code: string; name: string }[]>(open ? "/api/sites/options" : null);
  const { data, error, loading, reload } = useApi<Page<Client>>(`/api/clients${qs({ q: dq, service_type: type, page })}`);
  return (
    <>
      <PageHeader title="Clients & Services" subtitle="Common client directory. PRI, VPLS and Ethernet access services are kept as separate records."
        actions={<>
          <Link to="/reservations/new" className="btn-secondary"><Plus className="h-4 w-4" />New client access</Link>
          {can("clients.manage") && <button className="btn-primary" onClick={() => setOpen(true)}><Plus className="h-4 w-4" />Client</button>}</>} />
      <div className="card">
        <div className="flex flex-wrap gap-2 border-b border-line p-3">
          <input className="input max-w-xs" placeholder="Name, reference, ND / service reference…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
          <select className="input w-auto" value={type} onChange={(e) => { setType(e.target.value); setPage(1); }}>
            <option value="">All services</option>{SERVICE_TYPES.map((t) => <option key={t} value={t}>{human(t)}</option>)}</select>
        </div>
        {error ? <div className="p-4"><ErrorBox error={error} onRetry={reload} /></div> : loading && !data ? <Loading /> : !data?.items.length ? <Empty title="No clients found" /> : (
          <table className="w-full"><thead className="border-b border-line"><tr>
            <th className="th">Reference</th><th className="th">Client</th><th className="th">Site</th><th className="th">Contact</th><th className="th text-right">Services</th><th className="th text-right">Active accesses</th></tr></thead>
            <tbody className="divide-y divide-line/70">{data.items.map((c) => (
              <tr key={c.id} className="cursor-pointer hover:bg-panel2/60" onClick={() => nav(`/clients/${c.id}`)}>
                <td className="td mono">{c.reference}</td><td className="td font-medium">{c.name}</td><td className="td mono text-muted">{c.site?.code}</td>
                <td className="td text-muted">{c.contact_name}</td><td className="td text-right tabular-nums">{c.service_count}</td><td className="td text-right tabular-nums">{c.active_accesses}</td>
              </tr>))}</tbody></table>
        )}
        {data && <Pagination page={data.page} pages={data.pages} total={data.total} onPage={setPage} />}
      </div>
      <FormModal open={open} onClose={() => setOpen(false)} onSaved={(c: Client) => nav(`/clients/${c.id}`)} wide title="New client" url="/api/clients"
        initial={{}} fields={clientFields((sites.data ?? []).map((s) => [s.id, `${s.code} — ${s.name}`]))} />
    </>
  );
}

type Detail = Client & { services: Service[]; accesses: Access[]; reservations: Reservation[] };
type Tab = "overview" | "services" | "accesses" | "trace" | "reservations" | "activity";

export function ClientDetail() {
  const id = Number(useParams().id);
  const { data: c, error, reload } = useApi<Detail>(`/api/clients/${id}`);
  const { can } = useAuth();
  const [tab, setTab] = useState<Tab>("overview");
  const [modal, setModal] = useState<"edit" | "service" | null>(null);
  const [editSvc, setEditSvc] = useState<Service | null>(null);
  const [change, setChange] = useState<{ acc: Access; terminate: boolean } | null>(null);
  const sites = useApi<{ id: number; code: string; name: string }[]>(modal === "edit" ? "/api/sites/options" : null);
  useCrumbs([{ label: "Clients & Services", to: "/clients" }, { label: c?.name ?? "…" }]);
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!c) return <Loading />;
  const manage = can("clients.manage");
  return (
    <>
      <PageHeader title={c.name} subtitle={<span className="mono">{c.reference}</span>}
        actions={<>
          <Link className="btn-secondary" to={`/topology?mode=client&id=${c.id}`}><Share2 className="h-4 w-4" />Topology</Link>
          <Link className="btn-secondary" to={`/reservations/new?client_id=${c.id}`}><Plus className="h-4 w-4" />New access</Link>
          {manage && <button className="btn-secondary" onClick={() => setModal("edit")}><Pencil className="h-4 w-4" />Edit</button>}</>} />
      <Tabs value={tab} onChange={setTab} tabs={[
        { id: "overview", label: "Overview" }, { id: "services", label: "Services", count: c.services.length },
        { id: "accesses", label: "Access connections", count: c.accesses.filter((a) => a.status !== "TERMINATED").length },
        { id: "trace", label: "Trace client" }, { id: "reservations", label: "Reservation history", count: c.reservations.length },
        { id: "activity", label: "Activity" }]} />
      {tab === "overview" && (
        <div className="grid gap-4 lg:grid-cols-3">
          <div className="card p-4 lg:col-span-2"><dl>
            <KV label="Reference" value={c.reference} mono /><KV label="Main site" value={c.site && <Link className="hover:text-accent" to={`/sites/${c.site.id}`}>{c.site.code} — {c.site.name}</Link>} />
            <KV label="Address" value={c.address} /><KV label="Contact" value={[c.contact_name, c.contact_phone, c.contact_email].filter(Boolean).join(" · ")} />
            <KV label="Technical notes" value={c.technical_description && <span className="whitespace-pre-wrap">{c.technical_description}</span>} />
          </dl></div>
          <div className="card p-4"><h3 className="mb-2 text-sm font-semibold">Assigned resources</h3>
            {c.accesses.filter((a) => a.status !== "TERMINATED").map((a) => (
              <div key={a.id} className="border-b border-line/60 py-2 text-sm last:border-0">
                <div><Link className="hover:text-accent" to={`/equipment/${a.equipment.id}`}>{a.equipment.name}</Link> <span className="mono text-muted">{a.interface?.name}</span></div>
                <div className="text-xs text-muted">{a.vlan ? `VLAN ${a.vlan.vlan_id} (${a.vlan.scope})` : "no VLAN"}{a.ip_addresses.length > 0 && ` · ${a.ip_addresses.map((i) => i.address).join(", ")}`}</div>
              </div>))}
            {!c.accesses.some((a) => a.status !== "TERMINATED") && <div className="text-sm text-muted">No active access.</div>}
          </div>
        </div>
      )}
      {tab === "services" && (
        <>
          {manage && <div className="mb-3 flex justify-end"><button className="btn-primary" onClick={() => setModal("service")}><Plus className="h-4 w-4" />Service</button></div>}
          <div className="grid gap-3 md:grid-cols-2">
            {c.services.map((s) => (
              <div key={s.id} className="card p-4">
                <div className="flex items-start justify-between"><div><Pill value={s.service_type} tone={s.service_type === "PRI" ? "violet" : s.service_type === "VPLS" ? "blue" : "gray"} /> <span className="mono ml-1 font-medium">{s.reference}</span>
                  <div className="mt-1 text-sm text-muted">{s.name}</div></div>
                  <div className="flex items-center gap-2"><Pill value={s.status} />{manage && <button className="btn-ghost p-1" onClick={() => setEditSvc(s)}><Pencil className="h-3.5 w-3.5" /></button>}</div></div>
                <dl className="mt-2 text-sm">
                  <KV label="Bandwidth" value={s.bandwidth_mbps && `${s.bandwidth_mbps} Mbps`} />
                  <KV label="Activated" value={s.activation_date} />
                  {s.pri && Object.entries(s.pri).filter(([, v]) => v !== null && v !== "").map(([k, v]) => <KV key={k} label={human(k)} value={String(v)} />)}
                  {s.vpls && Object.entries(s.vpls).filter(([, v]) => v !== null && v !== "").map(([k, v]) => <KV key={k} label={human(k)} value={String(v)} />)}
                </dl>
              </div>))}
            {!c.services.length && <div className="card md:col-span-2"><Empty title="No services" /></div>}
          </div>
        </>
      )}
      {tab === "accesses" && (
        <div className="card">{!c.accesses.length ? <Empty title="No access connections" hint="Access connections are created when a client access request is approved." /> : (
          <table className="w-full"><thead className="border-b border-line"><tr><th className="th">Service</th><th className="th">Site / equipment</th><th className="th">Interface</th><th className="th">VLAN</th><th className="th">IP</th><th className="th">Bandwidth</th><th className="th">Status</th><th className="th" /></tr></thead>
            <tbody className="divide-y divide-line/70">{c.accesses.map((a) => (
              <tr key={a.id} className={cx(a.status === "TERMINATED" && "opacity-50")}>
                <td className="td">{a.service ? <><span className="text-xs text-muted">{a.service.service_type}</span> <span className="mono">{a.service.reference}</span></> : "—"}</td>
                <td className="td"><span className="mono text-muted">{a.site.code}</span> <Link className="hover:text-accent" to={`/equipment/${a.equipment.id}`}>{a.equipment.name}</Link></td>
                <td className="td mono">{a.interface?.name}</td><td className="td mono">{a.vlan?.vlan_id}</td>
                <td className="td mono">{a.ip_addresses.map((i) => i.address).join(", ")}</td>
                <td className="td tabular-nums">{a.bandwidth_mbps ? `${a.bandwidth_mbps} Mbps` : "—"}</td><td className="td"><Pill value={a.status} /></td>
                <td className="td whitespace-nowrap text-right">{a.status !== "TERMINATED" && <>
                  <button className="btn-ghost px-2 py-1 text-xs" onClick={() => setChange({ acc: a, terminate: false })}><GitBranch className="h-3.5 w-3.5" />Change</button>
                  <button className="btn-ghost px-2 py-1 text-xs text-red-400" onClick={() => setChange({ acc: a, terminate: true })}><XCircle className="h-3.5 w-3.5" />Terminate</button></>}</td>
              </tr>))}</tbody></table>)}
        </div>
      )}
      {tab === "trace" && <TraceView clientId={c.id} />}
      {tab === "reservations" && <div className="card"><ReservationTable items={c.reservations} /></div>}
      {tab === "activity" && <ActivityList entityType="client" entityId={c.id} />}

      <FormModal open={modal === "edit"} onClose={() => setModal(null)} onSaved={reload} wide title={`Edit ${c.name}`} url={`/api/clients/${c.id}`} method="put"
        initial={{ ...c, site_id: c.site?.id ?? "" }} transform={(b) => ({ ...b, row_version: c.row_version })}
        fields={clientFields((sites.data ?? []).map((s) => [s.id, `${s.code} — ${s.name}`]))} />
      <ServiceForm open={modal === "service" || !!editSvc} service={editSvc} clientId={c.id} onClose={() => { setModal(null); setEditSvc(null); }} onSaved={reload} />
      {change && <ChangeRequest access={change.acc} terminate={change.terminate} onClose={() => setChange(null)} />}
    </>
  );
}

const PRI_KEYS = ["number_range", "pilot_number", "channels", "signaling", "switch_name", "e1_count", "notes"];
const VPLS_KEYS = ["vpls_name", "vpls_id", "route_distinguisher", "route_target", "topology", "mtu", "notes"];

function ServiceForm({ open, service, clientId, onClose, onSaved }: { open: boolean; service: Service | null; clientId: number; onClose: () => void; onSaved: () => void }) {
  const initial: Record<string, unknown> = service ? { ...service } : { service_type: "ETHERNET_ACCESS", status: "PENDING" };
  if (service?.pri) PRI_KEYS.forEach((k) => (initial[`pri_${k}`] = service.pri![k]));
  if (service?.vpls) VPLS_KEYS.forEach((k) => (initial[`vpls_${k}`] = service.vpls![k]));
  const isPri = (v: Record<string, unknown>) => v.service_type === "PRI";
  const isVpls = (v: Record<string, unknown>) => v.service_type === "VPLS";
  return (
    <FormModal open={open} onClose={onClose} onSaved={onSaved} wide title={service ? `Edit ${service.reference}` : "New service"}
      url={service ? `/api/services/${service.id}` : `/api/clients/${clientId}/services`} method={service ? "put" : "post"} initial={initial}
      transform={(b) => {
        const out: Record<string, unknown> = {};
        const pri: Record<string, unknown> = {}; const vpls: Record<string, unknown> = {};
        Object.entries(b).forEach(([k, v]) => {
          if (k.startsWith("pri_")) pri[k.slice(4)] = v; else if (k.startsWith("vpls_")) vpls[k.slice(5)] = v; else out[k] = v;
        });
        if (b.service_type === "PRI") out.pri = pri;
        if (b.service_type === "VPLS") out.vpls = vpls;
        return out;
      }}
      fields={[
        { k: "service_type", label: "Service type", type: "select", options: SERVICE_TYPES, required: true, disabled: !!service },
        { k: "reference", label: "Service / ND reference", type: "mono", required: true }, { k: "name", label: "Name" },
        { k: "bandwidth_mbps", label: "Bandwidth (Mbps)", type: "number" }, { k: "status", label: "Status", type: "select", options: SERVICE_STATUSES },
        { k: "activation_date", label: "Activation date", type: "date" },
        { k: "pri_number_range", label: "PRI number range", show: isPri }, { k: "pri_pilot_number", label: "Pilot number", show: isPri },
        { k: "pri_channels", label: "Channels", type: "number", show: isPri }, { k: "pri_signaling", label: "Signaling", show: isPri },
        { k: "pri_switch_name", label: "Switch", show: isPri }, { k: "pri_e1_count", label: "E1 count", type: "number", show: isPri },
        { k: "vpls_vpls_name", label: "VPLS name", show: isVpls }, { k: "vpls_vpls_id", label: "VPLS / VC ID", type: "mono", show: isVpls },
        { k: "vpls_route_distinguisher", label: "Route distinguisher", type: "mono", show: isVpls }, { k: "vpls_route_target", label: "Route target", type: "mono", show: isVpls },
        { k: "vpls_topology", label: "Topology", type: "select", options: ["FULL_MESH", "HUB_SPOKE"], show: isVpls }, { k: "vpls_mtu", label: "MTU", type: "number", show: isVpls },
        { k: "description", label: "Description", type: "textarea", span: true },
      ]} />
  );
}

function ChangeRequest({ access, terminate, onClose }: { access: Access; terminate: boolean; onClose: () => void }) {
  const nav = useNavigate();
  const { user } = useAuth();
  const [scope, setScope] = useState("");
  const ifs = useApi<{ items: Iface[] }>(terminate ? null : `/api/equipment/${access.equipment.id}/interfaces`);
  const scopes = useApi<Scope[]>(terminate ? null : `/api/vlan-scopes/compatible?equipment_id=${access.equipment.id}`);
  const vlans = useApi<{ items: Vlan[] }>(scope ? `/api/vlans/allocatable?scope_id=${scope}` : null);
  const pools = useApi<Page<Subnet>>(terminate ? null : "/api/subnets?pool=1&per_page=200");
  const note = user?.role === "ADMIN" ? "As Administrator the change is applied immediately." : "The official access stays unchanged until the request is approved.";
  return (
    <FormModal open onClose={onClose} wide submitLabel={terminate ? "Request termination" : "Submit change request"}
      title={terminate ? `Terminate access of ${access.client.name}` : `Change access of ${access.client.name}`}
      url={`/api/client-accesses/${access.id}/change-requests`} onSaved={(r: Reservation) => nav(`/reservations/${r.id}`)}
      intro={<>{terminate ? "Releases the port, VLAN and IP addresses of this access. " : `Current: ${access.equipment.name} ${access.interface?.name ?? ""}, VLAN ${access.vlan?.vlan_id ?? "—"}, ${access.bandwidth_mbps ?? "—"} Mbps. Leave fields empty to keep them. `}{note}</>}
      initial={terminate ? { terminate: true } : {}} onValues={(v) => setScope(String(v.vlan_scope_id ?? ""))}
      transform={(b) => terminate ? { terminate: true, notes: b.notes } : Object.fromEntries(Object.entries(b).filter(([, v]) => v !== null))}
      fields={terminate ? [{ k: "notes", label: "Reason", type: "textarea", span: true }] : [
        { k: "interface_id", label: "New interface", type: "select", options: (ifs.data?.items ?? []).filter((i) => i.allocation_status === "FREE" || i.is_shared).map((i) => [i.id, `${i.name} (${i.allocation_status.toLowerCase()})`]) },
        { k: "vlan_scope_id", label: "VLAN scope", type: "select", options: (scopes.data ?? []).map((s) => [s.id, `${s.name} — ${s.reason}`]) },
        { k: "vlan_inventory_id", label: "New VLAN", type: "select", options: (vlans.data?.items ?? []).map((v) => [v.id, `${v.vlan_id}${v.name ? ` — ${v.name}` : ""}`]) },
        { k: "ip_subnet_id", label: "IP pool", type: "select", options: (pools.data?.items ?? []).map((p) => [p.id, `${p.cidr} (${p.free ?? "?"} free)`]) },
        { k: "ip_address", label: "New IP address", type: "mono" }, { k: "bandwidth_mbps", label: "New bandwidth (Mbps)", type: "number" },
        { k: "description", label: "New description", span: true }, { k: "notes", label: "Notes for the reviewer", type: "textarea", span: true },
      ]} />
  );
}

interface TraceAccess {
  access_id: number; status: string; service: { type: string; reference: string } | null; interface: string | null; vlan: number | null;
  reached_pe: boolean; backbone: { id: number; name: string; type: string; technology: string }[];
  hops: { equipment: { id: number; name: string; type: string; status: OpStatus; site: string }; link_to_next: { technology: string; from_interface: string | null; to_interface: string | null; kind: string } | null }[];
}

export function TraceView({ clientId }: { clientId: number }) {
  const { data, error } = useApi<{ client: { name: string }; accesses: TraceAccess[] }>(`/api/clients/${clientId}/trace`);
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading />;
  if (!data.accesses.length) return <div className="card"><Empty title="No active access to trace" /></div>;
  return (
    <div className="space-y-4">
      {data.accesses.map((t) => (
        <div key={t.access_id} className="card p-4">
          <div className="mb-3 flex items-center gap-2 text-sm"><Route className="h-4 w-4 text-accent" />
            <span className="font-medium">{t.service ? `${human(t.service.type)} ${t.service.reference}` : `Access #${t.access_id}`}</span>
            {!t.reached_pe && <span className="text-xs text-amber-500">· no documented path to a PE beyond the last device shown</span>}</div>
          <div className="flex flex-wrap items-center gap-2">
            <Hop title={data.client.name} sub="CLIENT" tone="client" />
            <Arrow label={t.vlan ? `VLAN ${t.vlan}` : undefined} />
            <Hop title={t.interface ?? "—"} sub="ACCESS PORT" mono />
            <Arrow />
            {t.hops.map((h, i) => (
              <Fragment key={h.equipment.id}>
                <Link to={`/equipment/${h.equipment.id}`}><Hop title={h.equipment.name} sub={`${h.equipment.type} · ${h.equipment.site}`} status={h.equipment.status} /></Link>
                {h.link_to_next && <Arrow label={`${h.link_to_next.from_interface ?? ""} ${human(h.link_to_next.technology)} ${h.link_to_next.to_interface ?? ""}`.trim()} />}
                {i === t.hops.length - 1 && t.backbone.length > 0 && <><Arrow /><Hop title={t.backbone.map((b) => b.name).join(", ")} sub="BACKBONE" /></>}
              </Fragment>
            ))}
          </div>
        </div>
      ))}
      <div className="text-xs text-muted">Only documented connections and uplink relationships are used. Missing links are not guessed.</div>
    </div>
  );
}

function Hop({ title, sub, status, mono, tone }: { title: string; sub: string; status?: OpStatus; mono?: boolean; tone?: "client" }) {
  return (
    <div className={cx("min-w-[110px] rounded-md border px-3 py-2 hover:border-accent/60", tone === "client" ? "border-accent/50 bg-accent/10" : "border-line bg-panel2")}>
      <div className={cx("truncate text-sm font-medium", mono && "mono")}>{title}</div>
      <div className="mt-0.5 flex items-center gap-1.5 text-[10px] uppercase tracking-wider text-muted">{sub}{status && <StatusBadge status={status} />}</div>
    </div>
  );
}

function Arrow({ label }: { label?: string }) {
  return <div className="flex flex-col items-center px-1 text-muted">{label && <span className="mono max-w-[140px] truncate text-[10px]">{label}</span>}<ArrowRight className="h-4 w-4" /></div>;
}

export function ReservationTable({ items, showSubmitter = true, sel }: { items: Reservation[]; showSubmitter?: boolean; sel?: Selection }) {
  const nav = useNavigate();
  if (!items.length) return <Empty title="No reservations" />;
  return (
    <table className="w-full"><thead className="border-b border-line"><tr>
      {sel && <th className="th w-8"><SelectAllBox s={sel} /></th>}
      <th className="th">Reference</th><th className="th">Kind</th><th className="th">Client</th><th className="th">Resources</th>
      {showSubmitter && <th className="th">Submitted by</th>}<th className="th">Submitted</th><th className="th">Status</th></tr></thead>
      <tbody className="divide-y divide-line/70">{items.map((r) => (
        <tr key={r.id} className={cx("cursor-pointer hover:bg-panel2/60", sel?.has(r.id) && "bg-accent/10")} onClick={() => nav(`/reservations/${r.id}`)}>
          {sel && <td className="td"><RowBox s={sel} id={r.id} /></td>}
          <td className="td mono">{r.reference}</td><td className="td text-xs text-muted">{human(r.kind)}</td>
          <td className="td">{r.client_label}<div className="text-xs text-muted">{human(r.service_type)}</div></td>
          <td className="td text-xs"><span>{r.equipment?.name}</span> <span className="mono text-muted">{r.interface?.name}</span>{r.vlan && <span className="mono text-muted"> · VLAN {r.vlan.vlan_id}</span>}{r.ip_address && <span className="mono text-muted"> · {r.ip_address}</span>}</td>
          {showSubmitter && <td className="td">{r.submitted_by.full_name}<div className="text-xs text-muted">{human(r.submitter_role)}</div></td>}
          <td className="td text-xs text-muted">{fmtDate(r.submitted_at)}</td><td className="td"><Pill value={r.status} /></td>
        </tr>))}</tbody></table>
  );
}
