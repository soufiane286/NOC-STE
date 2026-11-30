import { useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Download, Paperclip, Pencil, Plus } from "lucide-react";
import { api, ApiError, download, qs } from "../lib/api";
import { useApi, useDebounced } from "../lib/hooks";
import { useAuth } from "../lib/auth";
import type { Incident, Maintenance, Page } from "../lib/types";
import { useCrumbs } from "../components/Layout";
import { Empty, ErrorBox, fmtDate, human, KV, Loading, PageHeader, Pagination, Pill, Tabs, useToast } from "../components/ui";
import { FormModal, type FieldDef } from "../components/FormModal";

function usePickers(enabled: boolean) {
  const sites = useApi<{ id: number; code: string; name: string }[]>(enabled ? "/api/sites/options" : null);
  const eqs = useApi<Page<{ id: number; name: string; site: { code: string } }>>(enabled ? "/api/equipment?per_page=200" : null);
  const users = useApi<{ id: number; full_name: string; role: string }[]>(enabled ? "/api/users/directory" : null);
  return {
    sites: (sites.data ?? []).map((s) => [s.id, `${s.code} — ${s.name}`] as [number, string]),
    eqs: (eqs.data?.items ?? []).map((e) => [e.id, `${e.name} (${e.site.code})`] as [number, string]),
    users: (users.data ?? []).map((u) => [u.id, `${u.full_name} (${u.role.toLowerCase()})`] as [number, string]),
  };
}

function incidentFields(p: ReturnType<typeof usePickers>, manage: boolean, editing: boolean): FieldDef[] {
  return [
    { k: "title", label: "Title", required: true, span: true },
    { k: "priority", label: "Priority", type: "select", options: [["P1", "P1 — critical"], ["P2", "P2 — high"], ["P3", "P3 — medium"], ["P4", "P4 — low"]], required: true },
    ...(editing ? [{ k: "status", label: "Status", type: "select" as const, options: ["OPEN", "IN_PROGRESS", "RESOLVED", "CLOSED"] }] : []),
    { k: "site_id", label: "Site", type: "select", options: p.sites }, { k: "equipment_id", label: "Equipment", type: "select", options: p.eqs, hint: "The site is filled from the equipment." },
    ...(manage ? [{ k: "assigned_to_id", label: "Assigned technician", type: "select" as const, options: p.users }] : []),
    { k: "description", label: "Description", type: "textarea", span: true },
    ...(editing ? [{ k: "resolution", label: "Resolution", type: "textarea" as const, span: true, hint: "Required to resolve or close." }] : []),
  ];
}

function maintFields(p: ReturnType<typeof usePickers>): FieldDef[] {
  return [
    { k: "title", label: "Title", required: true, span: true },
    { k: "kind", label: "Kind", type: "select", options: ["PREVENTIVE", "CORRECTIVE", "UPGRADE", "INSPECTION", "OTHER"], required: true },
    { k: "status", label: "Status", type: "select", options: ["SCHEDULED", "IN_PROGRESS", "COMPLETED", "CANCELLED"] },
    { k: "equipment_id", label: "Equipment", type: "select", options: p.eqs }, { k: "site_id", label: "Site", type: "select", options: p.sites },
    { k: "scheduled_start", label: "Start", type: "datetime" }, { k: "scheduled_end", label: "End", type: "datetime" },
    { k: "technician_id", label: "Technician (user)", type: "select", options: p.users }, { k: "technician_name", label: "External technician" },
    { k: "description", label: "Work description", type: "textarea", span: true }, { k: "outcome", label: "Outcome / intervention report", type: "textarea", span: true },
  ];
}

export default function OperationsPage() {
  useCrumbs([{ label: "Incidents & Maintenance" }]);
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as "incidents" | "maintenance") ?? "incidents";
  const { can } = useAuth();
  const [open, setOpen] = useState<"incident" | "maint" | null>(null);
  const [editM, setEditM] = useState<Maintenance | null>(null);
  const [status, setStatus] = useState("OPEN,IN_PROGRESS");
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [page, setPage] = useState(1);
  const p = usePickers(!!open || !!editM);
  const nav = useNavigate();
  const incidents = useApi<Page<Incident>>(tab === "incidents" ? `/api/incidents${qs({ status, q: dq, page })}` : null);
  const maint = useApi<Page<Maintenance>>(tab === "maintenance" ? `/api/maintenance${qs({ q: dq, page })}` : null);
  return (
    <>
      <PageHeader title="Incidents & Maintenance" subtitle="Lightweight operational records: incidents, interventions and scheduled maintenance."
        actions={<>
          {can("ops.manage") && <button className="btn-secondary" onClick={() => setOpen("maint")}><Plus className="h-4 w-4" />Maintenance</button>}
          <button className="btn-primary" onClick={() => setOpen("incident")}><Plus className="h-4 w-4" />Incident</button></>} />
      <Tabs value={tab} onChange={(t) => { setParams({ tab: t }); setPage(1); }} tabs={[{ id: "incidents", label: "Incidents" }, { id: "maintenance", label: "Maintenance" }]} />
      <div className="card">
        <div className="flex flex-wrap gap-2 border-b border-line p-3">
          <input className="input max-w-xs" placeholder="Search…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
          {tab === "incidents" && <select className="input w-auto" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
            <option value="OPEN,IN_PROGRESS">Open & in progress</option><option value="RESOLVED,CLOSED">Resolved & closed</option><option value="">All</option></select>}
        </div>
        {tab === "incidents" && (!incidents.data ? <Loading /> : !incidents.data.items.length ? <Empty title="No incidents" /> : (
          <table className="w-full"><thead className="border-b border-line"><tr><th className="th">Ref</th><th className="th">Priority</th><th className="th">Title</th><th className="th">Where</th><th className="th">Assigned</th><th className="th">Opened</th><th className="th">Status</th></tr></thead>
            <tbody className="divide-y divide-line/70">{incidents.data.items.map((i) => (
              <tr key={i.id} className="cursor-pointer hover:bg-panel2/60" onClick={() => nav(`/incidents/${i.id}`)}>
                <td className="td mono text-xs">{i.reference}</td><td className="td"><Pill value={i.priority} /></td><td className="td font-medium">{i.title}</td>
                <td className="td text-sm text-muted">{i.equipment?.name ?? i.site?.code ?? "—"}</td><td className="td text-sm">{i.assigned_to?.full_name ?? <span className="text-muted">unassigned</span>}</td>
                <td className="td text-xs text-muted">{fmtDate(i.opened_at)}<div>{i.opened_by}</div></td><td className="td"><Pill value={i.status} /></td>
              </tr>))}</tbody></table>))}
        {tab === "maintenance" && (!maint.data ? <Loading /> : !maint.data.items.length ? <Empty title="No maintenance records" /> : (
          <table className="w-full"><thead className="border-b border-line"><tr><th className="th">Start</th><th className="th">Title</th><th className="th">Kind</th><th className="th">Equipment / site</th><th className="th">Technician</th><th className="th">Status</th><th className="th" /></tr></thead>
            <tbody className="divide-y divide-line/70">{maint.data.items.map((m) => (
              <tr key={m.id}>
                <td className="td text-xs">{fmtDate(m.scheduled_start)}</td><td className="td font-medium">{m.title}{m.outcome && <div className="text-xs font-normal text-muted">{m.outcome}</div>}</td>
                <td className="td text-xs text-muted">{human(m.kind)}</td>
                <td className="td text-sm">{m.equipment ? <Link className="hover:text-accent" to={`/equipment/${m.equipment.id}`}>{m.equipment.name}</Link> : m.site?.code}</td>
                <td className="td text-sm">{m.technician?.full_name ?? m.technician_name ?? "—"}</td><td className="td"><Pill value={m.status} /></td>
                <td className="td text-right">{can("ops.manage") && <button className="btn-ghost p-1.5" onClick={() => setEditM(m)}><Pencil className="h-3.5 w-3.5" /></button>}</td>
              </tr>))}</tbody></table>))}
        {(tab === "incidents" ? incidents.data : maint.data) && <Pagination {...(tab === "incidents" ? incidents.data! : maint.data!)} onPage={setPage} />}
      </div>
      <FormModal open={open === "incident"} onClose={() => setOpen(null)} onSaved={(i: Incident) => nav(`/incidents/${i.id}`)} wide title="Register incident" url="/api/incidents"
        initial={{ priority: "P3" }} fields={incidentFields(p, can("ops.manage"), false)} />
      <FormModal open={open === "maint" || !!editM} onClose={() => { setOpen(null); setEditM(null); }} onSaved={() => maint.reload()} wide
        title={editM ? `Edit ${editM.title}` : "Schedule maintenance"} url={editM ? `/api/maintenance/${editM.id}` : "/api/maintenance"} method={editM ? "put" : "post"}
        initial={editM ? { ...editM, equipment_id: editM.equipment?.id ?? "", site_id: editM.site?.id ?? "", technician_id: editM.technician?.id ?? "" } : { kind: "PREVENTIVE", status: "SCHEDULED" }}
        fields={maintFields(p)} />
    </>
  );
}

export function IncidentDetail() {
  const id = Number(useParams().id);
  const { data: i, error, reload } = useApi<Incident & { maintenance: Maintenance[] }>(`/api/incidents/${id}`);
  const { can } = useAuth();
  const [edit, setEdit] = useState(false);
  const [comment, setComment] = useState("");
  const p = usePickers(edit);
  const fileRef = useRef<HTMLInputElement>(null);
  const toast = useToast();
  useCrumbs([{ label: "Incidents & Maintenance", to: "/incidents" }, { label: i?.reference ?? "…" }]);
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!i) return <Loading />;
  const post = async () => {
    try { await api.post(`/api/incidents/${i.id}/comments`, { body: comment }); setComment(""); reload(); } catch (e) { toast("err", (e as ApiError).message); }
  };
  const upload = async (f: File) => {
    const fd = new FormData(); fd.append("file", f);
    try { await api.post(`/api/incidents/${i.id}/documents`, fd); toast("ok", "Attached."); reload(); } catch (e) { const ae = e as ApiError; toast("err", ae.fields.file ?? ae.message); }
  };
  return (
    <>
      <PageHeader title={i.title} subtitle={<span className="flex items-center gap-2"><span className="mono">{i.reference}</span><Pill value={i.priority} /><Pill value={i.status} /></span>}
        actions={can("ops.manage") && <button className="btn-secondary" onClick={() => setEdit(true)}><Pencil className="h-4 w-4" />Update</button>} />
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <section className="card p-4">{i.description ? <p className="whitespace-pre-wrap text-sm">{i.description}</p> : <p className="text-sm text-muted">No description.</p>}
            {i.resolution && <div className="mt-3 rounded-md border border-emerald-500/30 bg-emerald-500/5 p-3 text-sm"><b>Resolution:</b> {i.resolution}</div>}</section>
          <section className="card p-4">
            <h2 className="mb-3 text-sm font-semibold">Comments & intervention log</h2>
            <ul className="mb-3 space-y-3">{i.comments?.map((c) => <li key={c.id} className="rounded-md bg-panel2 px-3 py-2 text-sm"><div className="mb-1 text-xs text-muted">{c.username} · {fmtDate(c.created_at)}</div><div className="whitespace-pre-wrap">{c.body}</div></li>)}
              {!i.comments?.length && <li className="text-sm text-muted">No comments yet.</li>}</ul>
            <textarea className="input" placeholder="Add a comment…" value={comment} onChange={(e) => setComment(e.target.value)} />
            <div className="mt-2 flex justify-end"><button className="btn-primary" disabled={!comment.trim()} onClick={post}>Comment</button></div>
          </section>
        </div>
        <div className="space-y-4">
          <section className="card p-4"><dl className="text-sm">
            <KV label="Site" value={i.site && <Link className="hover:text-accent" to={`/sites/${i.site.id}`}>{i.site.code}</Link>} />
            <KV label="Equipment" value={i.equipment && <Link className="hover:text-accent" to={`/equipment/${i.equipment.id}`}>{i.equipment.name}</Link>} />
            <KV label="Assigned" value={i.assigned_to?.full_name} /><KV label="Opened" value={`${fmtDate(i.opened_at)} by ${i.opened_by}`} /><KV label="Resolved" value={i.resolved_at && fmtDate(i.resolved_at)} />
          </dl></section>
          <section className="card p-4">
            <div className="mb-2 flex items-center justify-between"><h2 className="text-sm font-semibold">Attachments</h2>
              <input ref={fileRef} type="file" hidden onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
              <button className="btn-ghost px-2 py-1 text-xs" onClick={() => fileRef.current?.click()}><Paperclip className="h-3.5 w-3.5" />Attach</button></div>
            {i.documents?.map((d) => <button key={d.id} className="flex w-full items-center gap-2 py-1 text-left text-sm hover:text-accent" onClick={() => download(`/api/incidents/${i.id}/documents/${d.id}`, d.original_name)}><Download className="h-3.5 w-3.5" />{d.original_name}</button>)}
            {!i.documents?.length && <div className="text-sm text-muted">None</div>}
          </section>
          {i.maintenance.length > 0 && <section className="card p-4"><h2 className="mb-2 text-sm font-semibold">Related maintenance</h2>{i.maintenance.map((m) => <div key={m.id} className="text-sm">{m.title} <Pill value={m.status} /></div>)}</section>}
        </div>
      </div>
      <FormModal open={edit} onClose={() => setEdit(false)} onSaved={reload} wide title={`Update ${i.reference}`} url={`/api/incidents/${i.id}`} method="put"
        initial={{ ...i, site_id: i.site?.id ?? "", equipment_id: i.equipment?.id ?? "", assigned_to_id: i.assigned_to?.id ?? "" }} fields={incidentFields(p, true, true)} />
    </>
  );
}
