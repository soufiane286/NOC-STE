import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { MapPin, Plus } from "lucide-react";
import { api, ApiError, qs } from "../lib/api";
import { useApi, useDebounced } from "../lib/hooks";
import { useAuth } from "../lib/auth";
import { OP_STATUSES, SITE_CATEGORIES, type Page, type Site } from "../lib/types";
import { useCrumbs } from "../components/Layout";
import { Confirm, cx, Empty, ErrorBox, Field, human, Loading, Modal, PageHeader, Pagination, Spinner, StatusBadge, useToast } from "../components/ui";
import { fieldErrors } from "../components/shared";
import { BulkSelect, fetchAllIds, RowBox, SelectAllBox, SelectionBar, useBulk, useSelection } from "../components/Bulk";

export default function Sites() {
  useCrumbs([{ label: "Sites & Locations" }]);
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  const dq = useDebounced(q);
  const [page, setPage] = useState(1);
  const [formOpen, setFormOpen] = useState(false);
  const nav = useNavigate();
  const category = params.get("category") ?? "";
  const status = params.get("status") ?? "";
  const city = params.get("city") ?? "";

  const { data, error, loading, reload } = useApi<Page<Site>>(`/api/sites${qs({ q: dq, category, status, city, page })}`);
  const canBulk = can("infra.manage");
  const sel = useSelection((data?.items ?? []).map((x) => x.id));
  const bulk = useBulk("sites", () => { sel.clear(); reload(); });
  const [confirmDel, setConfirmDel] = useState(false);
  const cities = useApi<string[]>("/api/sites/cities");

  const setFilter = (k: string, v: string) => {
    const p = new URLSearchParams(params);
    if (v) p.set(k, v); else p.delete(k);
    setParams(p, { replace: true });
    setPage(1);
  };

  return (
    <>
      <PageHeader title="Sites & Locations" subtitle="Registered infrastructure sites across all cities and areas."
        actions={can("infra.manage") && <button className="btn-primary" onClick={() => setFormOpen(true)}><Plus className="h-4 w-4" />New site</button>} />

      <div className="card">
        <div className="flex flex-wrap gap-2 border-b border-line p-3">
          <input className="input max-w-xs" placeholder="Search name, code, city, address…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
          <select className="input w-auto" value={category} onChange={(e) => setFilter("category", e.target.value)}>
            <option value="">All categories</option>
            {SITE_CATEGORIES.map((c) => <option key={c} value={c}>{human(c)}</option>)}
          </select>
          <select className="input w-auto" value={status} onChange={(e) => setFilter("status", e.target.value)}>
            <option value="">All statuses</option>
            {OP_STATUSES.map((s) => <option key={s} value={s}>{human(s)}</option>)}
          </select>
          <select className="input w-auto" value={city} onChange={(e) => setFilter("city", e.target.value)}>
            <option value="">All cities</option>
            {cities.data?.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </div>
        {canBulk && <SelectionBar s={sel} total={data?.total} pageCount={data?.items.length ?? 0} busy={bulk.busy}
          fetchAll={() => fetchAllIds(`/api/sites${qs({ q: dq, category, status, city })}`)}>
          <BulkSelect label="Set status" options={OP_STATUSES.map((x) => [x, human(x)])} onPick={(v) => bulk.run("status", [...sel.selected], { value: v }, `Status set to ${human(v)}`)} />
          <button className="btn-secondary py-1 text-xs text-red-400" onClick={() => setConfirmDel(true)}>Delete</button>
        </SelectionBar>}
        <Confirm open={confirmDel} onClose={() => setConfirmDel(false)} title={`Delete ${sel.count} site(s)?`}
          message="Sites that still have equipment, rooms, client accesses or VLAN scopes are skipped and reported."
          onConfirm={async () => { setConfirmDel(false); await bulk.run("delete", [...sel.selected], {}, "Deleted"); }} />
        {error ? <div className="p-4"><ErrorBox error={error} onRetry={reload} /></div>
          : loading && !data ? <Loading />
          : !data?.items.length ? <Empty title="No sites found"
              hint={dq || category || status || city ? "Try clearing the filters." : can("infra.manage") ? "Create the first site to start building the inventory." : "The Administrator has not registered any sites yet."} />
          : (
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead className="border-b border-line"><tr>
                  {canBulk && <th className="th w-8"><SelectAllBox s={sel} /></th>}
                  <th className="th">Code</th><th className="th">Name</th><th className="th">Category</th><th className="th">City</th>
                  <th className="th text-right">Equipment</th><th className="th">Coordinates</th><th className="th">Status</th>
                </tr></thead>
                <tbody className="divide-y divide-line/70">
                  {data.items.map((s) => (
                    <tr key={s.id} className={cx("cursor-pointer hover:bg-panel2/60", sel.has(s.id) && "bg-accent/10")} onClick={() => nav(`/sites/${s.id}`)}>
                      {canBulk && <td className="td"><RowBox s={sel} id={s.id} /></td>}
                      <td className="td mono font-medium"><Link to={`/sites/${s.id}`} onClick={(e) => e.stopPropagation()} className="hover:text-accent">{s.code}</Link></td>
                      <td className="td">{s.name}</td>
                      <td className="td text-muted">{human(s.category)}</td>
                      <td className="td">{s.city ?? <span className="text-muted">—</span>}</td>
                      <td className="td text-right tabular-nums">{s.equipment_count}</td>
                      <td className="td">{s.latitude !== null ? <span className="mono text-muted inline-flex items-center gap-1"><MapPin className="h-3 w-3" />{s.latitude.toFixed(4)}, {s.longitude?.toFixed(4)}</span> : <span className="text-xs text-amber-500/80">not set</span>}</td>
                      <td className="td"><StatusBadge status={s.status} source={s.status_source} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        {data && <Pagination page={data.page} pages={data.pages} total={data.total} onPage={setPage} />}
      </div>
      <SiteForm open={formOpen} onClose={() => setFormOpen(false)} onSaved={(s) => nav(`/sites/${s.id}`)} />
    </>
  );
}

const EMPTY = { name: "", code: "", city: "", region: "", address: "", latitude: "", longitude: "", category: "POP", description: "" };

export function SiteForm({ open, onClose, site, onSaved }: { open: boolean; onClose: () => void; site?: Site; onSaved: (s: Site) => void }) {
  const init = site
    ? Object.fromEntries(Object.keys(EMPTY).map((k) => [k, (site as unknown as Record<string, unknown>)[k] ?? ""])) as typeof EMPTY
    : EMPTY;
  const [v, setV] = useState<Record<string, string | number>>(init);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const [lastOpen, setLastOpen] = useState(false);
  if (open !== lastOpen) { setLastOpen(open); if (open) { setV(init); setErrors({}); } }

  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setV({ ...v, [k]: e.target.value });

  const save = async () => {
    setBusy(true);
    setErrors({});
    const body = { ...v, latitude: v.latitude === "" ? null : v.latitude, longitude: v.longitude === "" ? null : v.longitude };
    try {
      const s = site
        ? await api.put<Site>(`/api/sites/${site.id}`, { ...body, row_version: site.row_version })
        : await api.post<Site>("/api/sites", body);
      toast("ok", site ? "Site updated." : "Site created.");
      onSaved(s);
      onClose();
    } catch (e) {
      setErrors(fieldErrors(e));
      toast("err", (e as ApiError).message);
    } finally { setBusy(false); }
  };

  return (
    <Modal open={open} onClose={onClose} title={site ? `Edit ${site.code}` : "New site"} wide
      footer={<><button className="btn-secondary" onClick={onClose}>Cancel</button>
        <button className="btn-primary" disabled={busy} onClick={save}>{busy && <Spinner className="h-4 w-4 text-white" />}{site ? "Save changes" : "Create site"}</button></>}>
      <div className="grid gap-3.5 sm:grid-cols-2">
        <Field label="Site name *" error={errors.name}><input className="input" value={v.name} onChange={set("name")} /></Field>
        <Field label="Site code *" error={errors.code} hint="Unique; stored upper-case."><input className="input mono uppercase" value={v.code} onChange={set("code")} /></Field>
        <Field label="Category *" error={errors.category}>
          <select className="input" value={v.category} onChange={set("category")}>{SITE_CATEGORIES.map((c) => <option key={c} value={c}>{human(c)}</option>)}</select>
        </Field>
        <Field label="City" error={errors.city}><input className="input" value={v.city} onChange={set("city")} /></Field>
        <Field label="Region / area" error={errors.region}><input className="input" value={v.region} onChange={set("region")} /></Field>
        <Field label="Address" error={errors.address}><input className="input" value={v.address} onChange={set("address")} /></Field>
        <Field label="Latitude" error={errors.latitude} hint="Decimal degrees, e.g. 64.146600"><input className="input mono" inputMode="decimal" value={v.latitude} onChange={set("latitude")} /></Field>
        <Field label="Longitude" error={errors.longitude} hint="Leave both empty if unknown — never guessed."><input className="input mono" inputMode="decimal" value={v.longitude} onChange={set("longitude")} /></Field>
        <Field label="Description" error={errors.description} className="sm:col-span-2">
          <textarea className="input min-h-[80px]" value={v.description} onChange={set("description")} />
        </Field>
      </div>
    </Modal>
  );
}
