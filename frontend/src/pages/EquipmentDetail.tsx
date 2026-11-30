import { useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Activity, Download, FileText, Pencil, Share2, Trash2, Upload } from "lucide-react";
import { ConnectionsPanel, EquipmentInterfaces } from "./Interfaces";
import { IpTable } from "./Ipam";
import { ReservationTable } from "./Clients";
import type { Access, IP, Maintenance, Page, Reservation } from "../lib/types";
import { Pill, human } from "../components/ui";
import { api, ApiError, download } from "../lib/api";
import { useApi } from "../lib/hooks";
import { useAuth } from "../lib/auth";
import type { Equipment, OpStatus } from "../lib/types";
import { useCrumbs } from "../components/Layout";
import { Confirm, cx, Empty, ErrorBox, fmtDate, KV, Loading, Spinner, STATUS_HEX, StatusBadge, Tabs, TypeChip, useToast } from "../components/ui";
import { ActivityList, StatusModal } from "../components/shared";
import { EquipmentForm } from "./Equipment";

type Tab = "overview" | "interfaces" | "connections" | "ips" | "vlans" | "clients" | "reservations" | "documents" | "maintenance" | "activity";

export default function EquipmentDetail() {
  const id = Number(useParams().id);
  const { data: e, error, loading, reload } = useApi<Equipment>(`/api/equipment/${id}`);
  const { can } = useAuth();
  const admin = can("infra.manage");
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as Tab) || "overview";
  const setTab = (t: Tab) => setParams({ tab: t }, { replace: true });
  const [edit, setEdit] = useState(false);
  const [statusOpen, setStatusOpen] = useState(false);
  const [del, setDel] = useState(false);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const nav = useNavigate();
  useCrumbs([{ label: "Equipment Inventory", to: "/equipment" }, ...(e ? [{ label: e.site.code, to: `/sites/${e.site.id}` }, { label: e.name }] : [])]);

  if (loading && !e) return <Loading />;
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!e) return null;

  const remove = async () => {
    setBusy(true);
    try { await api.del(`/api/equipment/${e.id}`); toast("ok", `${e.name} deleted.`); nav("/equipment"); }
    catch (x) { toast("err", (x as ApiError).message); setDel(false); }
    finally { setBusy(false); }
  };


  return (
    <>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-xl font-semibold">{e.name}</h1>
            <TypeChip code={e.equipment_type.code} color={e.equipment_type.color} />
            <StatusBadge status={e.status} source={e.status_source} />
          </div>
          <div className="mt-1 text-sm text-muted">
            {e.hostname && <span className="mono mr-2">{e.hostname}</span>}
            <Link to={`/sites/${e.site.id}`} className="hover:text-accent">{e.site.name} ({e.site.code})</Link>
            {e.location && ` · ${e.location.name}`}{e.rack && ` · ${e.rack.name}${e.rack_position ? ` U${e.rack_position}` : ""}`}
          </div>
        </div>
        {admin && (
          <div className="flex gap-2">
            <Link className="btn-secondary" to={`/topology?mode=equipment&id=${e.id}`}><Share2 className="h-4 w-4" />Topology</Link>
            <button className="btn-secondary" onClick={() => setStatusOpen(true)}><Activity className="h-4 w-4" />Status</button>
            <button className="btn-secondary" onClick={() => setEdit(true)}><Pencil className="h-4 w-4" />Edit</button>
            <button className="btn-secondary text-red-400" onClick={() => setDel(true)}><Trash2 className="h-4 w-4" />Delete</button>
          </div>
        )}
      </div>

      <Tabs value={tab} onChange={setTab} tabs={[
        { id: "overview", label: "Overview" },
        { id: "interfaces", label: "Interfaces & Ports" },
        { id: "connections", label: "Connections" },
        { id: "ips", label: "IP Addresses" },
        { id: "vlans", label: "VLANs" },
        { id: "clients", label: "Connected Clients" },
        { id: "reservations", label: "Reservations" },
        { id: "documents", label: "Documents", count: e.documents?.length ?? 0 },
        { id: "maintenance", label: "Maintenance History" },
        { id: "activity", label: "Activity History" },
      ]} />

      {tab === "overview" && (
        <div className="grid gap-4 lg:grid-cols-3">
          <section className="card p-4 lg:col-span-2">
            <dl className="grid gap-x-8 md:grid-cols-2">
              <div>
                <KV label="Category" value={e.equipment_type.name} />
                <KV label="Vendor" value={e.manufacturer && <Link className="text-accent hover:underline" to={`/vendors/${e.manufacturer.id}`}>{e.manufacturer.name}</Link>} />
                <KV label="Model" value={e.model} />
                <KV label="Serial number" value={e.serial_number} mono />
                <KV label="Asset reference" value={e.asset_ref} mono />
                <KV label="Hardware version" value={e.hardware_version} />
                <KV label="Software version" value={e.software_version} mono />
              </div>
              <div>
                <KV label="Hostname" value={e.hostname} mono />
                <KV label="Management IP" value={e.management_ip} mono />
                <KV label="MAC address" value={e.mac_address} mono />
                <KV label="Installed" value={e.installation_date && fmtDate(e.installation_date, false)} />
                <KV label="Warranty until" value={e.warranty_expiration && <Warranty date={e.warranty_expiration} />} />
                <KV label="Vendor support" value={(e.support_contract_ref || e.support_expiration) && <span>{e.support_contract_ref && <span className="mono">{e.support_contract_ref}</span>}{e.support_expiration && <> · until <Warranty date={e.support_expiration} /></>}</span>} />
                <KV label="Status" value={<span className="text-xs text-muted">{e.status_updated_at ? `Manually reported ${fmtDate(e.status_updated_at)}` : "Never reported"}{e.status_note && ` — ${e.status_note}`}</span>} />
                <KV label="Last updated" value={fmtDate(e.updated_at)} />
              </div>
            </dl>
            {e.description && <div className="mt-3 whitespace-pre-wrap border-t border-line pt-3 text-sm">{e.description}</div>}
          </section>
          <section className="card p-4">
            <h2 className="mb-3 text-sm font-semibold">Rack placement</h2>
            {e.rack ? <RackElevation rackId={e.rack.id} highlight={e.id} /> : <div className="text-sm text-muted">Not mounted in a documented rack.</div>}
          </section>
        </div>
      )}
      {tab === "interfaces" && <EquipmentInterfaces equipmentId={e.id} />}
      {tab === "connections" && <ConnectionsPanel equipmentId={e.id} />}
      {tab === "ips" && <EquipmentIps equipmentId={e.id} />}
      {tab === "vlans" && <EquipmentVlans equipmentId={e.id} />}
      {tab === "clients" && <EquipmentClients equipmentId={e.id} />}
      {tab === "reservations" && <EquipmentReservations equipmentId={e.id} />}
      {tab === "maintenance" && <EquipmentMaintenance equipmentId={e.id} />}
      {tab === "documents" && <Documents e={e} admin={admin} reload={reload} />}
      {tab === "activity" && <ActivityList entityType="equipment" entityId={e.id} />}

      <EquipmentForm open={edit} onClose={() => setEdit(false)} equipment={e} onSaved={() => reload()} />
      <StatusModal<Equipment> open={statusOpen} onClose={() => setStatusOpen(false)} url={`/api/equipment/${e.id}/status`} current={e.status} onSaved={() => reload()} />
      <Confirm open={del} onClose={() => setDel(false)} onConfirm={remove} busy={busy} title={`Delete ${e.name}?`}
        message={<>This permanently deletes the equipment record and its attached documents. The deletion is kept in the audit log.</>} />
    </>
  );
}

function Warranty({ date }: { date: string }) {
  const expired = new Date(date) < new Date();
  return <span className={cx(expired && "text-amber-500")}>{fmtDate(date, false)}{expired && " (expired)"}</span>;
}

interface RackInfo { name: string; height_u: number; used_u: number; free_u: number; occupants: { id: number; name: string; rack_position: number; rack_units: number; type: string; status: OpStatus }[] }

export function RackElevation({ rackId, highlight }: { rackId: number; highlight: number }) {
  const { data } = useApi<RackInfo>(`/api/racks/${rackId}`);
  if (!data) return <Spinner />;
  const rows = Array.from({ length: data.height_u }, (_, i) => data.height_u - i);
  const at = new Map<number, RackInfo["occupants"][number]>();
  data.occupants.forEach((o) => at.set(o.rack_position + o.rack_units - 1, o));
  const covered = new Set<number>();
  data.occupants.forEach((o) => { for (let u = o.rack_position; u < o.rack_position + o.rack_units - 1; u++) covered.add(u); });
  return (
    <div>
      <div className="mb-2 text-xs text-muted">{data.name} · {data.used_u}U used · {data.free_u}U free</div>
      <div className="max-h-[420px] overflow-y-auto rounded border border-line bg-panel2 p-1 font-mono text-[10px]">
        {rows.map((u) => {
          if (covered.has(u)) return null;
          const o = at.get(u);
          return (
            <div key={u} className="flex items-stretch gap-1" style={{ height: (o ? o.rack_units : 1) * 14 }}>
              <span className="w-6 shrink-0 pt-px text-right text-muted">{u}</span>
              {o ? (
                <Link to={`/equipment/${o.id}`} className={cx("my-px flex flex-1 items-center gap-1.5 truncate rounded-sm border px-1.5",
                  o.id === highlight ? "border-accent bg-accent/25 text-fg" : "border-line bg-panel hover:border-accent/50")}>
                  <span className="h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: STATUS_HEX[o.status] }} />
                  <span className="truncate">{o.name}</span><span className="ml-auto text-muted">{o.type}</span>
                </Link>
              ) : <span className="my-px flex-1 rounded-sm border border-dashed border-line/60" />}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function Documents({ e, admin, reload }: { e: Equipment; admin: boolean; reload: () => void }) {
  const fileRef = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [toDelete, setToDelete] = useState<number | null>(null);
  const toast = useToast();
  const upload = async (f: File) => {
    const fd = new FormData();
    fd.append("file", f);
    setBusy(true);
    try { await api.post(`/api/equipment/${e.id}/documents`, fd); toast("ok", `${f.name} uploaded.`); reload(); }
    catch (x) { const ae = x as ApiError; toast("err", ae.fields.file ?? ae.message); }
    finally { setBusy(false); if (fileRef.current) fileRef.current.value = ""; }
  };
  const remove = async () => {
    try { await api.del(`/api/equipment/${e.id}/documents/${toDelete}`); toast("ok", "Document deleted."); reload(); }
    catch (x) { toast("err", (x as ApiError).message); }
    finally { setToDelete(null); }
  };
  const docs = e.documents ?? [];
  return (
    <div className="card">
      {admin && (
        <div className="flex justify-end border-b border-line p-3">
          <input ref={fileRef} type="file" hidden onChange={(x) => x.target.files?.[0] && upload(x.target.files[0])} />
          <button className="btn-primary" disabled={busy} onClick={() => fileRef.current?.click()}>
            {busy ? <Spinner className="h-4 w-4 text-white" /> : <Upload className="h-4 w-4" />}Upload document
          </button>
        </div>
      )}
      {docs.length === 0 ? <Empty title="No documents attached" hint="Datasheets, configs, diagrams and photos can be attached here." /> : (
        <ul className="divide-y divide-line">
          {docs.map((d) => (
            <li key={d.id} className="flex items-center gap-3 px-4 py-3">
              <FileText className="h-4 w-4 text-muted" />
              <div className="min-w-0 flex-1">
                <div className="truncate">{d.original_name}</div>
                <div className="text-xs text-muted">{(d.size_bytes / 1024).toFixed(1)} KB · {d.uploaded_by} · {fmtDate(d.uploaded_at)}</div>
              </div>
              <button className="btn-ghost p-1.5" title="Download"
                onClick={() => download(`/api/equipment/${e.id}/documents/${d.id}`, d.original_name).catch(() => toast("err", "Download failed."))}>
                <Download className="h-4 w-4" />
              </button>
              {admin && <button className="btn-ghost p-1.5 text-red-400" title="Delete" onClick={() => setToDelete(d.id)}><Trash2 className="h-4 w-4" /></button>}
            </li>
          ))}
        </ul>
      )}
      <Confirm open={toDelete !== null} onClose={() => setToDelete(null)} onConfirm={remove} title="Delete document?" message="The file will be permanently removed." />
    </div>
  );
}

function EquipmentIps({ equipmentId }: { equipmentId: number }) {
  const { data } = useApi<Page<IP>>(`/api/ip-addresses?equipment_id=${equipmentId}&per_page=200`);
  return <div className="card">{data ? <IpTable items={data.items} /> : <Loading />}<div className="border-t border-line px-3 py-2 text-xs text-muted">Addresses are recorded in IP Address Management.</div></div>;
}

function EquipmentClients({ equipmentId }: { equipmentId: number }) {
  const { data } = useApi<Page<Access>>(`/api/client-accesses?equipment_id=${equipmentId}&status=ACTIVE&per_page=200`);
  if (!data) return <Loading />;
  if (!data.items.length) return <div className="card"><Empty title="No active client on this equipment" /></div>;
  return (
    <div className="card"><table className="w-full"><thead className="border-b border-line"><tr><th className="th">Client</th><th className="th">Service</th><th className="th">Interface</th><th className="th">VLAN</th><th className="th">IP</th><th className="th">Bandwidth</th></tr></thead>
      <tbody className="divide-y divide-line/70">{data.items.map((a) => (
        <tr key={a.id}><td className="td"><Link className="hover:text-accent" to={`/clients/${a.client.id}`}>{a.client.name}</Link></td>
          <td className="td text-sm">{a.service && `${human(a.service.service_type)} ${a.service.reference}`}</td><td className="td mono">{a.interface?.name}</td>
          <td className="td mono">{a.vlan?.vlan_id}</td><td className="td mono">{a.ip_addresses.map((i) => i.address).join(", ")}</td><td className="td tabular-nums">{a.bandwidth_mbps && `${a.bandwidth_mbps} Mbps`}</td></tr>))}</tbody></table></div>
  );
}

function EquipmentVlans({ equipmentId }: { equipmentId: number }) {
  const acc = useApi<Page<Access>>(`/api/client-accesses?equipment_id=${equipmentId}&status=ACTIVE&per_page=200`);
  const scopes = useApi<{ id: number; name: string; reason: string; reuse_policy: string; counts: Record<string, number> }[]>(`/api/vlan-scopes/compatible?equipment_id=${equipmentId}`);
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <section className="card p-4"><h3 className="mb-2 text-sm font-semibold">VLAN scopes governing this device</h3>
        {!scopes.data ? <Loading /> : !scopes.data.length ? <div className="text-sm text-muted">No scope applies yet.</div> : scopes.data.map((s) => (
          <Link key={s.id} to={`/vlans/${s.id}`} className="flex items-center justify-between border-b border-line/60 py-2 text-sm last:border-0 hover:text-accent">
            <span>{s.name} <span className="text-xs text-muted">· {s.reason}</span></span><span className="text-xs text-emerald-500">{s.counts.AVAILABLE ?? 0} available</span></Link>))}</section>
      <section className="card p-4"><h3 className="mb-2 text-sm font-semibold">Client VLANs on this device</h3>
        {!acc.data ? <Loading /> : !acc.data.items.filter((a) => a.vlan).length ? <div className="text-sm text-muted">None assigned.</div> :
          acc.data.items.filter((a) => a.vlan).map((a) => <div key={a.id} className="flex justify-between border-b border-line/60 py-2 text-sm last:border-0">
            <span className="mono">VLAN {a.vlan!.vlan_id} <span className="text-muted">{a.vlan!.scope}</span></span><span>{a.client.name} <span className="mono text-muted">{a.interface?.name}</span></span></div>)}</section>
    </div>
  );
}

function EquipmentReservations({ equipmentId }: { equipmentId: number }) {
  const { data } = useApi<Page<Reservation>>(`/api/reservations?equipment_id=${equipmentId}&per_page=100`);
  return <div className="card">{data ? <ReservationTable items={data.items} /> : <Loading />}</div>;
}

function EquipmentMaintenance({ equipmentId }: { equipmentId: number }) {
  const { data } = useApi<Page<Maintenance>>(`/api/maintenance?equipment_id=${equipmentId}&per_page=100`);
  if (!data) return <Loading />;
  if (!data.items.length) return <div className="card"><Empty title="No maintenance recorded" hint="Schedule maintenance from Incidents & Maintenance." /></div>;
  return (
    <div className="card"><ul className="divide-y divide-line">{data.items.map((m) => (
      <li key={m.id} className="px-4 py-3"><div className="flex items-center gap-2"><span className="font-medium">{m.title}</span><Pill value={m.status} /><span className="text-xs text-muted">{human(m.kind)}</span>
        <span className="ml-auto text-xs text-muted">{fmtDate(m.scheduled_start)}</span></div>
        {m.outcome && <div className="mt-1 text-sm text-muted">{m.outcome}</div>}<div className="text-xs text-muted">{m.technician?.full_name ?? m.technician_name}</div></li>))}</ul></div>
  );
}
