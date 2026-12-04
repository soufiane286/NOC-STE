import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Plus } from "lucide-react";
import { api, ApiError, qs } from "../lib/api";
import { useApi, useDebounced } from "../lib/hooks";
import { useAuth } from "../lib/auth";
import { OP_STATUSES, type Equipment, type EquipmentType, type Manufacturer, type Page, type Rack, type Location } from "../lib/types";
import { useCrumbs } from "../components/Layout";
import { BulkSelect, fetchAllIds, RowBox, SelectAllBox, SelectionBar, useBulk, useSelection } from "../components/Bulk";
import { Confirm, cx, Empty, ErrorBox, Field, human, Loading, Modal, PageHeader, Pagination, Spinner, StatusBadge, TypeChip, useToast } from "../components/ui";
import { fieldErrors } from "../components/shared";

type SiteOpt = { id: number; name: string; code: string };

export default function EquipmentPage() {
  useCrumbs([{ label: "Equipment Inventory" }]);
  const { can } = useAuth();
  const [open, setOpen] = useState(false);
  const nav = useNavigate();
  return (
    <>
      <PageHeader title="Equipment Inventory" subtitle="Telecom and IT equipment across all sites."
        actions={can("infra.manage") && <button className="btn-primary" onClick={() => setOpen(true)}><Plus className="h-4 w-4" />New equipment</button>} />
      <EquipmentTable />
      <EquipmentForm open={open} onClose={() => setOpen(false)} onSaved={(e) => nav(`/equipment/${e.id}`)} />
    </>
  );
}

/** Reusable filtered table; on the inventory page filters live in the URL. */
export function EquipmentTable({ fixedSiteId }: { fixedSiteId?: number }) {
  const [params, setParams] = useSearchParams();
  const embedded = fixedSiteId !== undefined;
  const [local, setLocal] = useState<Record<string, string>>({});
  const get = (k: string) => (embedded ? local[k] : params.get(k)) ?? "";
  const set = (k: string, v: string) => {
    if (embedded) setLocal({ ...local, [k]: v });
    else { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p, { replace: true }); }
    setPage(1);
  };
  const [q, setQ] = useState(get("q"));
  const dq = useDebounced(q);
  const [page, setPage] = useState(1);
  const nav = useNavigate();
  const types = useApi<EquipmentType[]>("/api/equipment-types");
  const sites = useApi<SiteOpt[]>(embedded ? null : "/api/sites/options");

  const siteId = embedded ? fixedSiteId : get("site_id");
  const url = `/api/equipment${qs({ q: dq, site_id: siteId, type: get("type"), status: get("status"), rack_id: get("rack_id"), page })}`;
  const { data, error, loading, reload } = useApi<Page<Equipment>>(url);
  const filtered = !!(dq || get("type") || get("status") || get("rack_id") || (!embedded && get("site_id")));
  const { can } = useAuth();
  const canBulk = can("infra.manage");
  const sel = useSelection((data?.items ?? []).map((e) => e.id));
  const bulk = useBulk("equipment", () => { sel.clear(); reload(); });
  const [confirmDel, setConfirmDel] = useState(false);
  const listUrl = `/api/equipment${qs({ q: dq, site_id: siteId, type: get("type"), status: get("status"), rack_id: get("rack_id") })}`;

  return (
    <div className="card">
      <div className="flex flex-wrap gap-2 border-b border-line p-3">
        <input className="input max-w-xs" placeholder="Name, hostname, IP, serial, asset ref…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
        {!embedded && (
          <select className="input w-auto max-w-[220px]" value={get("site_id")} onChange={(e) => set("site_id", e.target.value)}>
            <option value="">All sites</option>
            {sites.data?.map((s) => <option key={s.id} value={s.id}>{s.code} — {s.name}</option>)}
          </select>
        )}
        <select className="input w-auto" value={get("type")} onChange={(e) => set("type", e.target.value)}>
          <option value="">All categories</option>
          {get("type").includes(",") && <option value={get("type")}>{get("type").replace(/,/g, " + ")}</option>}
          {types.data?.map((t) => <option key={t.id} value={t.code}>{t.name}</option>)}
        </select>
        <select className="input w-auto" value={get("status")} onChange={(e) => set("status", e.target.value)}>
          <option value="">All statuses</option>
          {OP_STATUSES.map((s) => <option key={s} value={s}>{human(s)}</option>)}
        </select>
        {get("rack_id") && <button className="btn-ghost text-xs" onClick={() => set("rack_id", "")}>Clear rack filter ×</button>}
      </div>
      {canBulk && <SelectionBar s={sel} total={data?.total} pageCount={data?.items.length ?? 0} fetchAll={() => fetchAllIds(listUrl)} busy={bulk.busy}>
        <BulkSelect label="Set status" options={OP_STATUSES.map((x) => [x, human(x)])} onPick={(v) => bulk.run("status", [...sel.selected], { value: v }, `Status set to ${human(v)}`)} />
        <button className="btn-secondary py-1 text-xs text-red-400" onClick={() => setConfirmDel(true)}>Delete</button>
      </SelectionBar>}
      <Confirm open={confirmDel} onClose={() => setConfirmDel(false)} title={`Delete ${sel.count} equipment record(s)?`}
        message="Equipment still referenced by client accesses, reservations or VLAN scopes is skipped and reported. Deletions are kept in the audit log."
        onConfirm={async () => { setConfirmDel(false); await bulk.run("delete", [...sel.selected], {}, "Deleted"); }} />
      {error ? <div className="p-4"><ErrorBox error={error} onRetry={reload} /></div>
        : loading && !data ? <Loading />
        : !data?.items.length ? <Empty title="No equipment found" hint={filtered ? "Try clearing the filters." : "No equipment has been registered here yet."} />
        : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="border-b border-line"><tr>
                {canBulk && <th className="th w-8"><SelectAllBox s={sel} /></th>}
                <th className="th">Name</th><th className="th">Category</th><th className="th">Hostname</th><th className="th">Mgmt IP</th>
                {!embedded && <th className="th">Site</th>}<th className="th">Model</th><th className="th">Rack</th><th className="th">Status</th>
              </tr></thead>
              <tbody className="divide-y divide-line/70">
                {data.items.map((e) => (
                  <tr key={e.id} className={cx("cursor-pointer hover:bg-panel2/60", sel.has(e.id) && "bg-accent/10")} onClick={() => nav(`/equipment/${e.id}`)}>
                    {canBulk && <td className="td"><RowBox s={sel} id={e.id} /></td>}
                    <td className="td font-medium"><Link to={`/equipment/${e.id}`} onClick={(x) => x.stopPropagation()} className="hover:text-accent">{e.name}</Link></td>
                    <td className="td"><TypeChip code={e.equipment_type.code} color={e.equipment_type.color} /></td>
                    <td className="td mono">{e.hostname ?? <span className="text-muted">—</span>}</td>
                    <td className="td mono">{e.management_ip ?? <span className="text-muted">—</span>}</td>
                    {!embedded && <td className="td"><Link to={`/sites/${e.site.id}`} onClick={(x) => x.stopPropagation()} className="mono hover:text-accent">{e.site.code}</Link></td>}
                    <td className="td text-muted">{[e.manufacturer?.name, e.model].filter(Boolean).join(" ") || "—"}</td>
                    <td className="td mono text-muted">{e.rack ? `${e.rack.name}${e.rack_position ? ` U${e.rack_position}` : ""}` : "—"}</td>
                    <td className="td"><StatusBadge status={e.status} source={e.status_source} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      {data && <Pagination page={data.page} pages={data.pages} total={data.total} onPage={setPage} />}
    </div>
  );
}

const BLANK: Record<string, string> = {
  name: "", hostname: "", asset_ref: "", equipment_type_id: "", manufacturer_id: "", model: "", serial_number: "",
  hardware_version: "", software_version: "", management_ip: "", mac_address: "", site_id: "", location_id: "", rack_id: "",
  rack_position: "", rack_units: "1", installation_date: "", warranty_expiration: "", support_contract_ref: "",
  support_expiration: "", description: "",
};

function fromEquipment(e: Equipment): Record<string, string> {
  const s = (x: unknown) => (x === null || x === undefined ? "" : String(x));
  return {
    ...BLANK,
    ...Object.fromEntries(Object.keys(BLANK).map((k) => [k, s((e as unknown as Record<string, unknown>)[k])])),
    equipment_type_id: s(e.equipment_type.id), manufacturer_id: s(e.manufacturer?.id), site_id: s(e.site.id),
    location_id: s(e.location?.id), rack_id: s(e.rack?.id),
  };
}

export function EquipmentForm({ open, onClose, equipment, onSaved }: {
  open: boolean; onClose: () => void; equipment?: Equipment; onSaved: (e: Equipment) => void;
}) {
  const [v, setV] = useState<Record<string, string>>(BLANK);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const types = useApi<EquipmentType[]>(open ? "/api/equipment-types" : null);
  const mfrs = useApi<Manufacturer[]>(open ? "/api/manufacturers" : null);
  const sites = useApi<SiteOpt[]>(open ? "/api/sites/options" : null);
  const locs = useApi<Location[]>(open && v.site_id ? `/api/locations?site_id=${v.site_id}` : null);
  const racks = useApi<Rack[]>(open && v.site_id ? `/api/racks?site_id=${v.site_id}` : null);

  useEffect(() => {
    if (open) { setV(equipment ? fromEquipment(equipment) : BLANK); setErrors({}); }
  }, [open, equipment]);

  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => {
    const val = e.target.value;
    setV((cur) => {
      const n = { ...cur, [k]: val };
      if (k === "site_id") { n.location_id = ""; n.rack_id = ""; n.rack_position = ""; }
      if (k === "rack_id") {
        if (!val) n.rack_position = "";
        else { const r = racks.data?.find((x) => String(x.id) === val); if (r) n.location_id = String(r.location_id); }
      }
      return n;
    });
  };

  const save = async () => {
    setBusy(true);
    setErrors({});
    const body: Record<string, unknown> = Object.fromEntries(Object.entries(v).map(([k, val]) => [k, val === "" ? null : val]));
    try {
      const r = equipment
        ? await api.put<Equipment>(`/api/equipment/${equipment.id}`, { ...body, row_version: equipment.row_version })
        : await api.post<Equipment>("/api/equipment", body);
      toast("ok", equipment ? "Equipment updated." : "Equipment created.");
      onSaved(r);
      onClose();
    } catch (e) {
      setErrors(fieldErrors(e));
      toast("err", (e as ApiError).message);
    } finally { setBusy(false); }
  };

  const visibleRacks = (racks.data ?? []).filter((r) => !v.location_id || String(r.location_id) === v.location_id);
  const inp = (k: string, label: string, extra?: { mono?: boolean; type?: string; hint?: string }) => (
    <Field label={label} error={errors[k]} hint={extra?.hint}>
      <input className={`input ${extra?.mono ? "mono" : ""}`} type={extra?.type ?? "text"} value={v[k]} onChange={set(k)} />
    </Field>
  );

  return (
    <Modal open={open} onClose={onClose} wide title={equipment ? `Edit ${equipment.name}` : "New equipment"}
      footer={<><button className="btn-secondary" onClick={onClose}>Cancel</button>
        <button className="btn-primary" onClick={save} disabled={busy}>{busy && <Spinner className="h-4 w-4 text-white" />}{equipment ? "Save changes" : "Create equipment"}</button></>}>
      <Section title="Identity">
        {inp("name", "Equipment name *")}
        <Field label="Category *" error={errors.equipment_type_id}>
          <select className="input" value={v.equipment_type_id} onChange={set("equipment_type_id")}>
            <option value="">Select…</option>
            {types.data?.map((t) => <option key={t.id} value={t.id}>{t.name} ({t.code})</option>)}
          </select>
        </Field>
        {inp("hostname", "Hostname", { mono: true })}
        {inp("asset_ref", "Asset reference", { mono: true })}
      </Section>
      <Section title="Hardware & software">
        <Field label="Vendor / manufacturer" error={errors.manufacturer_id} hint="Manage vendors under Infrastructure → Vendors.">
          <select className="input" value={v.manufacturer_id} onChange={set("manufacturer_id")}>
            <option value="">—</option>
            {mfrs.data?.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </select>
        </Field>
        {inp("model", "Model")}
        {inp("serial_number", "Serial number", { mono: true })}
        {inp("hardware_version", "Hardware version")}
        {inp("software_version", "Software version")}
      </Section>
      <Section title="Management">
        {inp("management_ip", "Management IP", { mono: true, hint: "IPv4 or IPv6" })}
        {inp("mac_address", "MAC address", { mono: true })}
      </Section>
      <Section title="Placement">
        <Field label="Site *" error={errors.site_id}>
          <select className="input" value={v.site_id} onChange={set("site_id")}>
            <option value="">Select…</option>
            {sites.data?.map((s) => <option key={s.id} value={s.id}>{s.code} — {s.name}</option>)}
          </select>
        </Field>
        <Field label="Room / data center" error={errors.location_id}>
          <select className="input" value={v.location_id} onChange={set("location_id")} disabled={!v.site_id}>
            <option value="">—</option>
            {locs.data?.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
          </select>
        </Field>
        <Field label="Rack" error={errors.rack_id}>
          <select className="input" value={v.rack_id} onChange={set("rack_id")} disabled={!v.site_id}>
            <option value="">—</option>
            {visibleRacks.map((r) => <option key={r.id} value={r.id}>{r.location_name} / {r.name} ({r.height_u}U)</option>)}
          </select>
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Position (lowest U)" error={errors.rack_position}>
            <input className="input mono" inputMode="numeric" value={v.rack_position} onChange={set("rack_position")} disabled={!v.rack_id} />
          </Field>
          <Field label="Height (U)" error={errors.rack_units}>
            <input className="input mono" inputMode="numeric" value={v.rack_units} onChange={set("rack_units")} />
          </Field>
        </div>
      </Section>
      <Section title="Lifecycle">
        {inp("installation_date", "Installation date", { type: "date" })}
        {inp("warranty_expiration", "Warranty expiration", { type: "date" })}
        {inp("support_contract_ref", "Vendor support contract", { mono: true })}
        {inp("support_expiration", "Vendor support until", { type: "date", hint: "End of support / maintenance contract" })}
        <Field label="Description" error={errors.description} className="sm:col-span-2">
          <textarea className="input min-h-[70px]" value={v.description} onChange={set("description")} />
        </Field>
      </Section>
    </Modal>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <fieldset className="mb-4 last:mb-0">
      <legend className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-muted">{title}</legend>
      <div className="grid gap-3 sm:grid-cols-2">{children}</div>
    </fieldset>
  );
}
