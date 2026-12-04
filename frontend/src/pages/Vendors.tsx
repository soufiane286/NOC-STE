import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AlertTriangle, ExternalLink, LifeBuoy, Mail, Pencil, Phone, Plus, Trash2 } from "lucide-react";
import { api, ApiError } from "../lib/api";
import { useApi, useDebounced } from "../lib/hooks";
import { useAuth } from "../lib/auth";
import { useCrumbs } from "../components/Layout";
import { Confirm, cx, Empty, ErrorBox, fmtDate, human, KV, Loading, PageHeader, Pill, StatusBadge, useToast } from "../components/ui";
import { FormModal, type FieldDef } from "../components/FormModal";
import type { OpStatus } from "../lib/types";

export const VENDOR_KINDS = ["MANUFACTURER", "SUPPLIER", "INTEGRATOR", "SERVICE_PROVIDER", "OTHER"];

export interface Vendor {
  id: number; name: string; kind: string; website: string | null; account_number: string | null;
  contact_name: string | null; contact_email: string | null; contact_phone: string | null;
  support_phone: string | null; support_email: string | null; support_portal: string | null;
  escalation_notes: string | null; notes: string | null; equipment_count?: number; support_expiring?: number;
}

const FIELDS: FieldDef[] = [
  { k: "name", label: "Vendor name", required: true },
  { k: "kind", label: "Type", type: "select", options: VENDOR_KINDS, required: true },
  { k: "website", label: "Website", placeholder: "https://…" },
  { k: "account_number", label: "Customer / account number", type: "mono" },
  { k: "contact_name", label: "Account manager" },
  { k: "contact_email", label: "Account manager e-mail" },
  { k: "contact_phone", label: "Account manager phone" },
  { k: "support_phone", label: "Support / TAC phone" },
  { k: "support_email", label: "Support e-mail" },
  { k: "support_portal", label: "Support portal URL", placeholder: "https://…" },
  { k: "escalation_notes", label: "Escalation procedure", type: "textarea", span: true },
  { k: "notes", label: "Notes", type: "textarea", span: true },
];

const link = (url: string | null) => url && (url.startsWith("http") ? url : `https://${url}`);

export default function VendorsPage() {
  useCrumbs([{ label: "Vendors" }]);
  const { can } = useAuth();
  const admin = can("infra.manage");
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [kind, setKind] = useState("");
  const { data, error, loading, reload } = useApi<Vendor[]>(`/api/manufacturers?q=${encodeURIComponent(dq)}${kind ? `&kind=${kind}` : ""}`);
  const [open, setOpen] = useState(false);
  const nav = useNavigate();
  return (
    <>
      <PageHeader title="Vendors" subtitle="Manufacturers, suppliers and integrators with their support contacts and the equipment they cover."
        actions={admin && <button className="btn-primary" onClick={() => setOpen(true)}><Plus className="h-4 w-4" />Vendor</button>} />
      <div className="mb-4 flex flex-wrap gap-2">
        <input className="input max-w-xs" placeholder="Search vendors…" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="input w-auto" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">All types</option>{VENDOR_KINDS.map((k) => <option key={k} value={k}>{human(k)}</option>)}</select>
      </div>
      {error ? <ErrorBox error={error} onRetry={reload} /> : loading && !data ? <Loading /> : !data?.length ? (
        <div className="card"><Empty title="No vendors yet" hint={admin ? "Add your manufacturers and suppliers with their support contacts." : undefined} /></div>
      ) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {data.map((v) => (
            <Link key={v.id} to={`/vendors/${v.id}`} className="card card-hover p-4">
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-3">
                  <span className="icon-chip bg-brand text-sm font-extrabold text-white shadow-glow">{v.name.slice(0, 2).toUpperCase()}</span>
                  <div><div className="font-bold">{v.name}</div><div className="text-xs text-muted">{human(v.kind)}</div></div>
                </div>
                {(v.support_expiring ?? 0) > 0 && <span title="Vendor support ends within 90 days or has ended" className="flex items-center gap-1 rounded-full bg-amber-500/15 px-2 py-0.5 text-[11px] font-semibold text-amber-500"><AlertTriangle className="h-3 w-3" />{v.support_expiring}</span>}
              </div>
              <div className="mt-3 space-y-1 text-sm text-muted">
                {v.support_phone && <div className="flex items-center gap-2"><Phone className="h-3.5 w-3.5" />{v.support_phone}</div>}
                {v.support_email && <div className="flex items-center gap-2"><Mail className="h-3.5 w-3.5" />{v.support_email}</div>}
                {!v.support_phone && !v.support_email && <div className="italic">No support contact recorded</div>}
              </div>
              <div className="mt-3 border-t border-line/60 pt-2 text-xs text-muted"><b className="text-fg">{v.equipment_count}</b> equipment</div>
            </Link>
          ))}
        </div>
      )}
      <FormModal open={open} onClose={() => setOpen(false)} onSaved={(v: Vendor) => nav(`/vendors/${v.id}`)} wide title="New vendor"
        url="/api/manufacturers" initial={{ kind: "MANUFACTURER" }} fields={FIELDS} />
    </>
  );
}

interface VendorDetail extends Vendor {
  models: { model: string; count: number }[];
  equipment: { id: number; name: string; model: string | null; type: string; site: string; status: OpStatus; serial_number: string | null;
    support_contract_ref: string | null; support_expiration: string | null; warranty_expiration: string | null }[];
}

export function VendorDetailPage() {
  const id = Number(useParams().id);
  const { data: v, error, reload } = useApi<VendorDetail>(`/api/manufacturers/${id}`);
  const { can } = useAuth();
  const admin = can("infra.manage");
  const [edit, setEdit] = useState(false);
  const [del, setDel] = useState(false);
  const toast = useToast();
  const nav = useNavigate();
  useCrumbs([{ label: "Vendors", to: "/vendors" }, { label: v?.name ?? "…" }]);
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!v) return <Loading />;
  const today = new Date().toISOString().slice(0, 10);
  const soon = new Date(Date.now() + 90 * 864e5).toISOString().slice(0, 10);
  const remove = async () => {
    try { await api.del(`/api/manufacturers/${v.id}`); toast("ok", "Vendor deleted."); nav("/vendors"); }
    catch (e) { toast("err", (e as ApiError).message); setDel(false); }
  };
  return (
    <>
      <PageHeader title={v.name} subtitle={human(v.kind)}
        actions={admin && <>
          <button className="btn-secondary" onClick={() => setEdit(true)}><Pencil className="h-4 w-4" />Edit</button>
          <button className="btn-secondary text-red-400" onClick={() => setDel(true)}><Trash2 className="h-4 w-4" /></button></>} />
      <div className="mb-4 grid gap-4 lg:grid-cols-3">
        <section className="card p-5">
          <h2 className="mb-3 flex items-center gap-2 font-bold"><LifeBuoy className="h-4 w-4 text-accent" />Support</h2>
          <dl className="text-sm">
            <KV label="Phone" value={v.support_phone && <a className="text-accent" href={`tel:${v.support_phone}`}>{v.support_phone}</a>} />
            <KV label="E-mail" value={v.support_email && <a className="text-accent" href={`mailto:${v.support_email}`}>{v.support_email}</a>} />
            <KV label="Portal" value={v.support_portal && <a className="inline-flex items-center gap-1 text-accent" target="_blank" rel="noreferrer" href={link(v.support_portal)!}>Open <ExternalLink className="h-3 w-3" /></a>} />
            <KV label="Account no." value={v.account_number} mono />
          </dl>
          {v.escalation_notes && <div className="mt-3 rounded-lg bg-panel2 p-3 text-sm whitespace-pre-wrap"><b>Escalation:</b> {v.escalation_notes}</div>}
        </section>
        <section className="card p-5">
          <h2 className="mb-3 font-bold">Account management</h2>
          <dl className="text-sm">
            <KV label="Contact" value={v.contact_name} />
            <KV label="E-mail" value={v.contact_email && <a className="text-accent" href={`mailto:${v.contact_email}`}>{v.contact_email}</a>} />
            <KV label="Phone" value={v.contact_phone} />
            <KV label="Website" value={v.website && <a className="inline-flex items-center gap-1 text-accent" target="_blank" rel="noreferrer" href={link(v.website)!}>{v.website}<ExternalLink className="h-3 w-3" /></a>} />
          </dl>
          {v.notes && <p className="mt-3 text-sm text-muted whitespace-pre-wrap">{v.notes}</p>}
        </section>
        <section className="card p-5">
          <h2 className="mb-3 font-bold">Installed base</h2>
          <div className="mb-3 flex gap-6"><div><div className="text-3xl font-extrabold">{v.equipment_count}</div><div className="text-xs text-muted">equipment</div></div>
            <div><div className={cx("text-3xl font-extrabold", (v.support_expiring ?? 0) > 0 && "text-amber-500")}>{v.support_expiring}</div><div className="text-xs text-muted">support ending ≤ 90 days</div></div></div>
          {v.models.slice(0, 6).map((m) => <div key={m.model} className="flex justify-between border-b border-line/50 py-1 text-sm last:border-0"><span>{m.model}</span><span className="tabular-nums text-muted">{m.count}</span></div>)}
        </section>
      </div>
      <div className="card overflow-x-auto">
        {!v.equipment.length ? <Empty title="No equipment from this vendor" hint="Set the vendor on equipment records (Equipment → Edit)." /> : (
          <table className="w-full"><thead className="border-b border-line"><tr>
            <th className="th">Equipment</th><th className="th">Model</th><th className="th">Site</th><th className="th">Serial</th><th className="th">Support contract</th><th className="th">Support until</th><th className="th">Warranty</th><th className="th">Status</th></tr></thead>
            <tbody className="divide-y divide-line/70">{v.equipment.map((e) => (
              <tr key={e.id} className="cursor-pointer" onClick={() => nav(`/equipment/${e.id}`)}>
                <td className="td font-medium">{e.name} <span className="text-xs text-muted">{e.type}</span></td><td className="td text-muted">{e.model}</td>
                <td className="td mono">{e.site}</td><td className="td mono text-muted">{e.serial_number}</td><td className="td mono">{e.support_contract_ref ?? "—"}</td>
                <td className="td">{e.support_expiration ? <span className={cx(e.support_expiration < today ? "text-red-400" : e.support_expiration <= soon ? "text-amber-500" : "")}>{fmtDate(e.support_expiration, false)}{e.support_expiration < today && " (ended)"}</span> : <span className="text-muted">—</span>}</td>
                <td className="td text-muted">{e.warranty_expiration ? fmtDate(e.warranty_expiration, false) : "—"}</td>
                <td className="td"><StatusBadge status={e.status} /></td>
              </tr>))}</tbody></table>
        )}
      </div>
      <FormModal open={edit} onClose={() => setEdit(false)} onSaved={reload} wide title={`Edit ${v.name}`} url={`/api/manufacturers/${v.id}`} method="put" initial={{ ...v }} fields={FIELDS} />
      <Confirm open={del} onClose={() => setDel(false)} onConfirm={remove} title={`Delete ${v.name}?`} message="Vendors referenced by equipment cannot be deleted." />
      {v.equipment.length > 0 && <div className="mt-2 text-xs text-muted"><Pill value="Tip" tone="blue" /> Support contracts and end-of-support dates are set on each equipment record.</div>}
    </>
  );
}
