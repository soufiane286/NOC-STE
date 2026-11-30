import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Activity, Globe2, Pencil, Plus, Share2, Trash2 } from "lucide-react";
import { api, ApiError } from "../lib/api";
import { useApi } from "../lib/hooks";
import { useAuth } from "../lib/auth";
import { RackElevation } from "./EquipmentDetail";
import { LINK_TYPES, LOCATION_KINDS, type Rack, type Location, type SiteDetail as SD, type Site } from "../lib/types";
import { useCrumbs } from "../components/Layout";
import { Confirm, Empty, ErrorBox, Field, fmtDate, human, KV, Loading, Modal, Spinner, StatusBadge, Tabs, useToast } from "../components/ui";
import { ActivityList, fieldErrors, StatusModal } from "../components/shared";
import { SiteForm } from "./Sites";
import { EquipmentTable } from "./Equipment";

type Tab = "overview" | "equipment" | "locations" | "links" | "activity";

export default function SiteDetail() {
  const id = Number(useParams().id);
  const { data: s, error, loading, reload } = useApi<SD>(`/api/sites/${id}`);
  const { can } = useAuth();
  const admin = can("infra.manage");
  const [tab, setTab] = useState<Tab>("overview");
  const [edit, setEdit] = useState(false);
  const [statusOpen, setStatusOpen] = useState(false);
  const [del, setDel] = useState(false);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const nav = useNavigate();
  useCrumbs([{ label: "Sites & Locations", to: "/sites" }, { label: s ? s.code : "…" }]);

  if (loading && !s) return <Loading />;
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!s) return null;

  const remove = async () => {
    setBusy(true);
    try {
      await api.del(`/api/sites/${s.id}`);
      toast("ok", `Site ${s.code} deleted.`);
      nav("/sites");
    } catch (e) {
      toast("err", (e as ApiError).message);
      setDel(false);
    } finally { setBusy(false); }
  };

  return (
    <>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="text-xl font-semibold">{s.name}</h1>
            <span className="mono rounded bg-panel2 px-2 py-0.5 text-muted">{s.code}</span>
            <StatusBadge status={s.status} source={s.status_source} />
          </div>
          <div className="mt-1 text-sm text-muted">{human(s.category)}{s.city && ` · ${s.city}`}{s.region && `, ${s.region}`}</div>
        </div>
        <div className="flex gap-2">
          <Link className="btn-secondary" to={`/topology?mode=site&id=${s.id}`}><Share2 className="h-4 w-4" />Topology</Link>
          {s.latitude !== null && <Link className="btn-secondary" to="/map"><Globe2 className="h-4 w-4" />Map</Link>}
        {admin && (
          <>
            <button className="btn-secondary" onClick={() => setStatusOpen(true)}><Activity className="h-4 w-4" />Status</button>
            <button className="btn-secondary" onClick={() => setEdit(true)}><Pencil className="h-4 w-4" />Edit</button>
            <button className="btn-secondary text-red-400" onClick={() => setDel(true)}><Trash2 className="h-4 w-4" />Delete</button>
          </>
        )}
        </div>
      </div>

      <Tabs value={tab} onChange={setTab} tabs={[
        { id: "overview", label: "Overview" },
        { id: "equipment", label: "Equipment", count: s.equipment_count },
        { id: "locations", label: "Rooms & racks", count: s.locations.length },
        { id: "links", label: "Connected sites", count: s.links.length },
        { id: "activity", label: "Activity history" },
      ]} />

      {tab === "overview" && (
        <div className="grid gap-4 lg:grid-cols-3">
          <section className="card p-4 lg:col-span-2">
            <dl>
              <KV label="Name" value={s.name} />
              <KV label="Code" value={s.code} mono />
              <KV label="Category" value={human(s.category)} />
              <KV label="City" value={s.city} />
              <KV label="Region / area" value={s.region} />
              <KV label="Address" value={s.address} />
              <KV label="Coordinates" mono value={s.latitude !== null ? `${s.latitude}, ${s.longitude}` : null} />
              <KV label="Status" value={<span className="flex flex-wrap items-center gap-2"><StatusBadge status={s.status} source={s.status_source} />
                {s.status_updated_at && <span className="text-xs text-muted">reported {fmtDate(s.status_updated_at)}{s.status_note && ` — ${s.status_note}`}</span>}</span>} />
              <KV label="Description" value={s.description && <span className="whitespace-pre-wrap">{s.description}</span>} />
              <KV label="Last updated" value={fmtDate(s.updated_at)} />
            </dl>
          </section>
          <section className="card p-4">
            <h2 className="mb-3 text-sm font-semibold">Equipment installed</h2>
            {s.equipment_by_type.length === 0 ? <div className="text-sm text-muted">No equipment at this site.</div> : (
              <ul className="space-y-1.5">
                {s.equipment_by_type.map((t) => (
                  <li key={t.code}><Link className="flex justify-between rounded px-2 py-1 hover:bg-panel2" to={`/equipment?site_id=${s.id}&type=${t.code}`}>
                    <span>{t.name}</span><span className="tabular-nums text-muted">{t.count}</span></Link></li>
                ))}
              </ul>
            )}
            <SiteClients siteId={s.id} />
          </section>
        </div>
      )}
      {tab === "equipment" && <EquipmentTable fixedSiteId={s.id} />}
      {tab === "locations" && <LocationsPanel site={s} admin={admin} reload={reload} />}
      {tab === "links" && <LinksPanel site={s} admin={admin} reload={reload} />}
      {tab === "activity" && <ActivityList entityType="site" entityId={s.id} />}

      <SiteForm open={edit} onClose={() => setEdit(false)} site={s} onSaved={() => reload()} />
      <StatusModal<Site> open={statusOpen} onClose={() => setStatusOpen(false)} url={`/api/sites/${s.id}/status`} current={s.status} onSaved={() => reload()} />
      <Confirm open={del} onClose={() => setDel(false)} onConfirm={remove} busy={busy} title={`Delete site ${s.code}?`}
        message={<>This permanently removes the site record and its documented site relationships. Sites that still have equipment or rooms cannot be deleted.</>} />
    </>
  );
}

function LocationsPanel({ site, admin, reload }: { site: SD; admin: boolean; reload: () => void }) {
  const [locOpen, setLocOpen] = useState(false);
  const [rackFor, setRackFor] = useState<Location | null>(null);
  const [rack, setRack] = useState<Rack | null>(null);
  const toast = useToast();
  const delItem = async (url: string, label: string) => {
    if (!window.confirm(`Delete ${label}? This cannot be undone.`)) return;
    try { await api.del(url); toast("ok", `${label} deleted.`); reload(); } catch (e) { toast("err", (e as ApiError).message); }
  };
  return (
    <>
      {admin && <div className="mb-3 flex justify-end"><button className="btn-primary" onClick={() => setLocOpen(true)}><Plus className="h-4 w-4" />Add room / data center</button></div>}
      {site.locations.length === 0 ? <div className="card"><Empty title="No rooms or data centers" hint="Rooms and racks let equipment be placed precisely." /></div> : (
        <div className="grid gap-3 md:grid-cols-2">
          {site.locations.map((l) => (
            <section key={l.id} className="card p-4">
              <div className="mb-2 flex items-start justify-between">
                <div><div className="font-medium">{l.name}</div><div className="text-xs text-muted">{human(l.kind)}{l.floor && ` · floor ${l.floor}`}</div></div>
                {admin && <div className="flex gap-1">
                  <button className="btn-ghost px-2 py-1 text-xs" onClick={() => setRackFor(l)}><Plus className="h-3.5 w-3.5" />Rack</button>
                  <button className="btn-ghost px-2 py-1 text-red-400" title="Delete room" onClick={() => delItem(`/api/locations/${l.id}`, l.name)}><Trash2 className="h-3.5 w-3.5" /></button>
                </div>}
              </div>
              {!l.racks?.length ? <div className="text-sm text-muted">No racks.</div> : (
                <ul className="divide-y divide-line/70">
                  {l.racks.map((r) => (
                    <li key={r.id} className="flex items-center justify-between py-1.5">
                      <button onClick={() => setRack(r)} className="hover:text-accent"><span className="mono">{r.name}</span> <span className="text-xs text-muted">{r.height_u}U · view elevation</span></button>
                      {admin && <button className="btn-ghost p-1 text-red-400" title="Delete rack" onClick={() => delItem(`/api/racks/${r.id}`, `rack ${r.name}`)}><Trash2 className="h-3.5 w-3.5" /></button>}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          ))}
        </div>
      )}
      <Modal open={!!rack} onClose={() => setRack(null)} title={`Rack ${rack?.name ?? ""} — ${rack?.location_name ?? ""}`}
        footer={<Link className="btn-secondary" to={`/equipment?site_id=${site.id}&rack_id=${rack?.id}`}>List equipment in this rack</Link>}>
        {rack && <RackElevation rackId={rack.id} highlight={0} />}
        {admin && <p className="mt-3 text-xs text-muted">Assign equipment to rack positions from the equipment form; overlapping positions are rejected.</p>}
      </Modal>
      <SimpleForm open={locOpen} onClose={() => setLocOpen(false)} title="Add room / data center" url={`/api/sites/${site.id}/locations`} onSaved={reload}
        initial={{ name: "", kind: "EQUIPMENT_ROOM", floor: "", description: "" }}
        fields={[{ k: "name", label: "Name *" }, { k: "kind", label: "Kind *", options: LOCATION_KINDS as unknown as string[] }, { k: "floor", label: "Floor" }, { k: "description", label: "Description" }]} />
      <SimpleForm open={!!rackFor} onClose={() => setRackFor(null)} title={`Add rack in ${rackFor?.name ?? ""}`} url={`/api/locations/${rackFor?.id}/racks`} onSaved={reload}
        initial={{ name: "", height_u: "42", description: "" }}
        fields={[{ k: "name", label: "Rack name *" }, { k: "height_u", label: "Height (U) *" }, { k: "description", label: "Description" }]} />
    </>
  );
}

function LinksPanel({ site, admin, reload }: { site: SD; admin: boolean; reload: () => void }) {
  const [open, setOpen] = useState(false);
  const opts = useApi<{ id: number; name: string; code: string }[]>(open ? "/api/sites/options" : null);
  const toast = useToast();
  const remove = async (id: number) => {
    if (!window.confirm("Remove this documented site relationship?")) return;
    try { await api.del(`/api/sites/${site.id}/links/${id}`); toast("ok", "Relationship removed."); reload(); } catch (e) { toast("err", (e as ApiError).message); }
  };
  return (
    <>
      {admin && <div className="mb-3 flex justify-end"><button className="btn-primary" onClick={() => setOpen(true)}><Plus className="h-4 w-4" />Document a connection</button></div>}
      <div className="card">
        {site.links.length === 0 ? <Empty title="No documented site connections" hint="Only relationships entered by the Administrator are shown — none are inferred." /> : (
          <table className="w-full"><thead className="border-b border-line"><tr><th className="th">Connected site</th><th className="th">Type</th><th className="th">Description</th><th className="th" /></tr></thead>
            <tbody className="divide-y divide-line/70">{site.links.map((l) => (
              <tr key={l.id}>
                <td className="td"><Link className="hover:text-accent" to={`/sites/${l.other_site!.id}`}>{l.other_site!.name} <span className="mono text-muted">{l.other_site!.code}</span></Link></td>
                <td className="td">{human(l.link_type)}</td><td className="td text-muted">{l.description}</td>
                <td className="td text-right">{admin && <button className="btn-ghost p-1 text-red-400" onClick={() => remove(l.id)}><Trash2 className="h-3.5 w-3.5" /></button>}</td>
              </tr>))}</tbody></table>
        )}
      </div>
      <SimpleForm open={open} onClose={() => setOpen(false)} title="Document a site connection" url={`/api/sites/${site.id}/links`} onSaved={reload}
        initial={{ other_site_id: "", link_type: "FIBER", description: "" }}
        fields={[
          { k: "other_site_id", label: "Connected site *", options: (opts.data ?? []).filter((o) => o.id !== site.id).map((o) => [String(o.id), `${o.code} — ${o.name}`]) },
          { k: "link_type", label: "Connection type *", options: LINK_TYPES as unknown as string[] },
          { k: "description", label: "Description" },
        ]} />
    </>
  );
}

type FieldDef = { k: string; label: string; options?: (string | [string, string])[] };

function SimpleForm({ open, onClose, title, url, initial, fields, onSaved }: {
  open: boolean; onClose: () => void; title: string; url: string; initial: Record<string, string>; fields: FieldDef[]; onSaved: () => void;
}) {
  const [v, setV] = useState(initial);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [was, setWas] = useState(false);
  const toast = useToast();
  if (open !== was) { setWas(open); if (open) { setV(initial); setErrors({}); } }
  const save = async () => {
    setBusy(true);
    try { await api.post(url, v); toast("ok", "Saved."); onSaved(); onClose(); }
    catch (e) { setErrors(fieldErrors(e)); toast("err", (e as ApiError).message); }
    finally { setBusy(false); }
  };
  return (
    <Modal open={open} onClose={onClose} title={title}
      footer={<><button className="btn-secondary" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy} onClick={save}>{busy && <Spinner className="h-4 w-4 text-white" />}Save</button></>}>
      <div className="space-y-3.5">
        {fields.map((f) => (
          <Field key={f.k} label={f.label} error={errors[f.k]}>
            {f.options ? (
              <select className="input" value={v[f.k]} onChange={(e) => setV({ ...v, [f.k]: e.target.value })}>
                {v[f.k] === "" && <option value="">Select…</option>}
                {f.options.map((o) => Array.isArray(o) ? <option key={o[0]} value={o[0]}>{o[1]}</option> : <option key={o} value={o}>{human(o)}</option>)}
              </select>
            ) : <input className="input" value={v[f.k]} onChange={(e) => setV({ ...v, [f.k]: e.target.value })} />}
          </Field>
        ))}
      </div>
    </Modal>
  );
}

function SiteClients({ siteId }: { siteId: number }) {
  const { data } = useApi<{ items: { id: number; client: { id: number; name: string }; equipment: { name: string }; interface: { name: string } | null }[]; total: number }>(`/api/client-accesses?site_id=${siteId}&status=ACTIVE&per_page=10`);
  return (
    <div className="mt-4 border-t border-line pt-3">
      <h2 className="mb-2 text-sm font-semibold">Associated clients {data && <span className="text-muted">({data.total})</span>}</h2>
      {!data?.items.length ? <div className="text-sm text-muted">No active client access at this site.</div> : data.items.map((a) => (
        <Link key={a.id} to={`/clients/${a.client.id}`} className="flex justify-between py-1 text-sm hover:text-accent"><span>{a.client.name}</span><span className="mono text-xs text-muted">{a.equipment.name} {a.interface?.name}</span></Link>))}
    </div>
  );
}
