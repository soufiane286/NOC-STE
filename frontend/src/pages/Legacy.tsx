import { useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Download, FileSpreadsheet, RefreshCw, Upload } from "lucide-react";
import { api, ApiError, download, qs } from "../lib/api";
import { useApi } from "../lib/hooks";
import type { Page } from "../lib/types";
import { RequirePerm, useCrumbs } from "../components/Layout";
import { Confirm, cx, Empty, ErrorBox, Field, fmtDate, Loading, Modal, PageHeader, Pagination, Pill, Spinner, useToast } from "../components/ui";

interface Entity { id: string; title: string; step: number; fields: { key: string; label: string; required: boolean; hint: string }[] }
interface Batch {
  id: number; entity_type: string; source_file: string; source_sheet: string | null; source_kind: string; columns: string[];
  status: string; created_by: string | null; created_at: string; committed_at: string | null; counts: Record<string, number>;
  mapping?: Record<string, string>; fields?: Entity["fields"]; summary?: Record<string, number> | null;
}
interface Rec { id: number; row_number: number; raw: Record<string, string>; overrides: Record<string, string>; mapped: Record<string, unknown> | null; status: string; target_id: number | null; errors: { severity: string; field: string | null; message: string }[] }

const ORDER_NOTE = "Recommended order: sites → equipment → interfaces → subnets → IP addresses → VLAN inventory → clients → services. Missing references are reported, never invented.";

export default function LegacyPage() {
  return <RequirePerm perm="imports.manage"><LegacyPageInner /></RequirePerm>;
}

function LegacyPageInner() {
  useCrumbs([{ label: "Legacy Data Transition" }]);
  const entities = useApi<Entity[]>("/api/imports/entities");
  const [page, setPage] = useState(1);
  const batches = useApi<Page<Batch>>(`/api/imports${qs({ page })}`);
  const [entity, setEntity] = useState("sites");
  const [source, setSource] = useState("file");
  const [sheets, setSheets] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const toast = useToast();
  const nav = useNavigate();

  const upload = async (sheet?: string) => {
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file); fd.append("entity_type", entity); fd.append("source", source);
    if (sheet) fd.append("sheet", sheet);
    setBusy(true);
    try {
      const r = await api.post<Batch & { needs_sheet?: boolean; sheets?: string[] }>("/api/imports", fd);
      if (r.needs_sheet) { setSheets(r.sheets ?? []); return; }
      setSheets(null);
      toast("ok", `${file.name} staged.`);
      nav(`/legacy/${r.id}`);
    } catch (e) { const ae = e as ApiError; toast("err", Object.values(ae.fields)[0] ?? ae.message); }
    finally { setBusy(false); }
  };

  return (
    <RequirePerm perm="imports.manage">
      <PageHeader title="Legacy Data Transition" subtitle="Import Excel, CSV and Grist CSV exports into a staging area. Nothing reaches production until you commit it." />
      <div className="grid gap-4 lg:grid-cols-3">
        <section className="card p-5 lg:col-span-1">
          <h2 className="mb-3 font-semibold">Stage a file</h2>
          <div className="space-y-3">
            <Field label="The file contains"><select className="input" value={entity} onChange={(e) => setEntity(e.target.value)}>
              {entities.data?.map((x) => <option key={x.id} value={x.id}>{x.step}. {x.title}</option>)}</select></Field>
            <Field label="Source"><select className="input" value={source} onChange={(e) => setSource(e.target.value)}>
              <option value="file">Excel / CSV file</option><option value="grist">Grist CSV export</option></select></Field>
            <input ref={fileRef} type="file" accept=".xlsx,.xlsm,.csv,.tsv,.txt" hidden onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            <button className="btn-secondary w-full" onClick={() => fileRef.current?.click()}><FileSpreadsheet className="h-4 w-4" />{file ? file.name : "Choose file…"}</button>
            <button className="btn-primary w-full" disabled={!file || busy} onClick={() => upload()}>{busy ? <Spinner className="h-4 w-4 text-white" /> : <Upload className="h-4 w-4" />}Upload to staging</button>
            <p className="text-xs text-muted">{ORDER_NOTE}</p>
            <p className="text-xs text-muted">Imported ports and VLANs are staged as <b>NEEDS VALIDATION</b> — a port is never considered free just because no client is recorded on it.</p>
          </div>
        </section>
        <section className="card lg:col-span-2">
          <div className="border-b border-line px-4 py-3 font-semibold">Import batches</div>
          {!batches.data ? <Loading /> : !batches.data.items.length ? <Empty title="No imports yet" hint="The application works without any import; migrate gradually when ready." /> : (
            <table className="w-full"><thead className="border-b border-line"><tr><th className="th">File</th><th className="th">Content</th><th className="th">Rows</th><th className="th">Status</th><th className="th">Created</th></tr></thead>
              <tbody className="divide-y divide-line/70">{batches.data.items.map((b) => {
                const total = Object.values(b.counts).reduce((a, c) => a + c, 0);
                return (
                  <tr key={b.id} className="cursor-pointer hover:bg-panel2/60" onClick={() => nav(`/legacy/${b.id}`)}>
                    <td className="td"><div className="truncate font-medium">{b.source_file}</div><div className="text-xs text-muted">{b.source_kind}{b.source_sheet && ` · ${b.source_sheet}`}</div></td>
                    <td className="td">{entities.data?.find((e) => e.id === b.entity_type)?.title ?? b.entity_type}</td>
                    <td className="td text-xs">{total} · <span className="text-emerald-500">{(b.counts.VALID ?? 0) + (b.counts.WARNING ?? 0)} ready</span> · <span className="text-blue-400">{b.counts.IMPORTED ?? 0} imported</span>{(b.counts.ERROR ?? 0) > 0 && <span className="text-red-400"> · {b.counts.ERROR} errors</span>}</td>
                    <td className="td"><Pill value={b.status} /></td><td className="td text-xs text-muted">{fmtDate(b.created_at)}<div>{b.created_by}</div></td>
                  </tr>);
              })}</tbody></table>
          )}
          {batches.data && <Pagination page={batches.data.page} pages={batches.data.pages} total={batches.data.total} onPage={setPage} />}
        </section>
      </div>
      <Modal open={!!sheets} onClose={() => setSheets(null)} title="Choose the worksheet">
        <p className="mb-3 text-sm text-muted">This workbook has several worksheets. Each worksheet is staged as its own batch.</p>
        <div className="space-y-1.5">{sheets?.map((s) => <button key={s} className="btn-secondary w-full justify-start" onClick={() => upload(s)}>{s}</button>)}</div>
      </Modal>
    </RequirePerm>
  );
}

export function BatchDetail() {
  return <RequirePerm perm="imports.manage"><BatchDetailInner /></RequirePerm>;
}

function BatchDetailInner() {
  const id = Number(useParams().id);
  const { data: b, error, reload } = useApi<Batch>(`/api/imports/${id}`);
  const [filter, setFilter] = useState("");
  const [page, setPage] = useState(1);
  const recs = useApi<Page<Rec>>(`/api/imports/${id}/records${qs({ status: filter, page, per_page: 50 })}`);
  const [mapping, setMapping] = useState<Record<string, string> | null>(null);
  const [editing, setEditing] = useState<Rec | null>(null);
  const [confirm, setConfirm] = useState<"commit" | "cancel" | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  useCrumbs([{ label: "Legacy Data Transition", to: "/legacy" }, { label: b?.source_file ?? "…" }]);
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!b || !b.fields) return <Loading />;
  const mp = mapping ?? b.mapping ?? {};
  const ready = (b.counts.VALID ?? 0) + (b.counts.WARNING ?? 0);
  const closed = b.status === "CANCELLED";
  const refresh = () => { reload(); recs.reload(); };

  const saveMapping = async () => {
    setBusy(true);
    try { await api.put(`/api/imports/${id}/mapping`, { mapping: mp }); setMapping(null); toast("ok", "Mapping applied; records revalidated."); refresh(); }
    catch (e) { toast("err", (e as ApiError).message); } finally { setBusy(false); }
  };
  const doCommit = async () => {
    setBusy(true);
    try {
      const r = await api.post<{ imported: number }>(`/api/imports/${id}/commit`, { include_warnings: true });
      toast("ok", `${r.imported} record(s) imported.`); refresh();
    } catch (e) { toast("err", (e as ApiError).message); } finally { setBusy(false); setConfirm(null); }
  };
  const doCancel = async () => { await api.post(`/api/imports/${id}/cancel`); setConfirm(null); refresh(); };

  return (
    <RequirePerm perm="imports.manage">
      <PageHeader title={b.source_file} subtitle={<>{b.entity_type.replace(/_/g, " ")} · {b.source_kind}{b.source_sheet && ` · sheet ${b.source_sheet}`} · <Pill value={b.status} /></>}
        actions={<>
          <button className="btn-secondary" onClick={() => download(`/api/imports/${id}/report`, `import-${id}-report.csv`)}><Download className="h-4 w-4" />Report</button>
          <button className="btn-secondary" onClick={async () => { await api.post(`/api/imports/${id}/revalidate`); refresh(); }}><RefreshCw className="h-4 w-4" />Revalidate</button>
          {!closed && <button className="btn-secondary text-red-400" onClick={() => setConfirm("cancel")}>Cancel batch</button>}
          {!closed && <button className="btn-primary" disabled={!ready || busy} onClick={() => setConfirm("commit")}>Import {ready} record(s)</button>}</>} />

      <div className="mb-4 grid gap-4 lg:grid-cols-3">
        <section className="card p-4 lg:col-span-2">
          <div className="mb-3 flex items-center justify-between"><h2 className="text-sm font-semibold">Field mapping</h2>
            {mapping && <button className="btn-primary py-1 text-xs" disabled={busy} onClick={saveMapping}>Apply mapping</button>}</div>
          <div className="grid gap-2 sm:grid-cols-2">
            {b.fields.map((f) => (
              <label key={f.key} className="flex items-center gap-2 text-sm">
                <span className="w-44 shrink-0 truncate" title={f.hint}>{f.label}{f.required && <span className="text-red-400"> *</span>}</span>
                <select className={cx("input py-1 text-xs", !mp[f.key] && f.required && "border-red-500/60")} disabled={closed} value={mp[f.key] ?? ""}
                  onChange={(e) => setMapping({ ...mp, [f.key]: e.target.value })}>
                  <option value="">— not mapped —</option>{b.columns.map((c) => <option key={c} value={c}>{c}</option>)}</select>
              </label>))}
          </div>
        </section>
        <section className="card p-4">
          <h2 className="mb-3 text-sm font-semibold">Validation</h2>
          {["VALID", "WARNING", "DUPLICATE", "ERROR", "SKIPPED", "IMPORTED"].map((s) => (
            <button key={s} onClick={() => { setFilter(filter === s ? "" : s); setPage(1); }}
              className={cx("mb-1 flex w-full items-center justify-between rounded px-2 py-1.5 text-sm hover:bg-panel2", filter === s && "bg-accent/10")}>
              <Pill value={s} /><span className="tabular-nums">{b.counts[s] ?? 0}</span></button>))}
          <p className="mt-3 text-xs text-muted">Valid and warning rows are imported. Duplicates and errors stay in staging until corrected or skipped.</p>
        </section>
      </div>

      <div className="card overflow-x-auto">
        {!recs.data ? <Loading /> : !recs.data.items.length ? <Empty title="No records in this view" /> : (
          <table className="w-full text-sm"><thead className="border-b border-line"><tr><th className="th">Row</th><th className="th">Status</th><th className="th">Mapped values</th><th className="th">Findings</th><th className="th" /></tr></thead>
            <tbody className="divide-y divide-line/70">{recs.data.items.map((r) => (
              <tr key={r.id} className="align-top">
                <td className="td mono text-muted">{r.row_number}</td>
                <td className="td"><Pill value={r.status} />{r.target_id && <div className="mt-1 text-[11px] text-muted">id {r.target_id}</div>}</td>
                <td className="td text-xs">{b.fields!.filter((f) => mp[f.key] || r.overrides[f.key]).map((f) => (
                  <div key={f.key}><span className="text-muted">{f.label}:</span> <span className={cx("mono", r.overrides[f.key] && "text-accent")}>{r.overrides[f.key] ?? r.raw[mp[f.key]] ?? ""}</span></div>))}</td>
                <td className="td text-xs">{r.errors.map((e, i) => <div key={i} className={e.severity === "ERROR" ? "text-red-400" : "text-amber-500"}>{e.field && <b>{e.field}: </b>}{e.message}</div>)}</td>
                <td className="td text-right">{r.status !== "IMPORTED" && !closed && <button className="btn-ghost px-2 py-1 text-xs" onClick={() => setEditing(r)}>Correct</button>}</td>
              </tr>))}</tbody></table>
        )}
        {recs.data && <Pagination page={recs.data.page} pages={recs.data.pages} total={recs.data.total} onPage={setPage} />}
      </div>
      {editing && <CorrectRecord batch={b} mapping={mp} rec={editing} onClose={() => setEditing(null)} onSaved={refresh} />}
      <Confirm open={confirm === "commit"} onClose={() => setConfirm(null)} onConfirm={doCommit} danger={false} confirmLabel="Import" busy={busy}
        title={`Import ${ready} record(s)?`} message="Records are revalidated and written to the production database in a single transaction. If any row fails, nothing is imported. Source file, sheet and row references are kept." />
      <Confirm open={confirm === "cancel"} onClose={() => setConfirm(null)} onConfirm={doCancel} title="Cancel this batch?" message="Staged records stay available for reference but can no longer be imported." confirmLabel="Cancel batch" />
      <div className="mt-3 text-xs text-muted">{ORDER_NOTE} <Link to="/legacy" className="text-accent">Back to batches</Link></div>
    </RequirePerm>
  );
}

function CorrectRecord({ batch, mapping, rec, onClose, onSaved }: { batch: Batch; mapping: Record<string, string>; rec: Rec; onClose: () => void; onSaved: () => void }) {
  const [v, setV] = useState<Record<string, string>>(() => Object.fromEntries(batch.fields!.map((f) => [f.key, rec.overrides[f.key] ?? rec.raw[mapping[f.key]] ?? ""])));
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const save = async (skip = false) => {
    setBusy(true);
    const overrides = Object.fromEntries(Object.entries(v).filter(([k, x]) => x !== (rec.raw[mapping[k]] ?? "")));
    try { const r = await api.patch<Rec>(`/api/imports/${batch.id}/records/${rec.id}`, { overrides, skip }); toast(r.status === "ERROR" ? "err" : "ok", `Row ${rec.row_number}: ${r.status.toLowerCase()}`); onSaved(); onClose(); }
    catch (e) { toast("err", (e as ApiError).message); } finally { setBusy(false); }
  };
  return (
    <Modal open onClose={onClose} wide title={`Correct row ${rec.row_number}`}
      footer={<><button className="btn-secondary" onClick={() => save(true)} disabled={busy}>Skip this row</button><button className="btn-secondary" onClick={onClose}>Cancel</button>
        <button className="btn-primary" disabled={busy} onClick={() => save()}>Save & revalidate</button></>}>
      <p className="mb-3 text-xs text-muted">Corrections are stored separately; the original value from the file is kept for traceability.</p>
      <div className="grid gap-3 sm:grid-cols-2">{batch.fields!.map((f) => (
        <Field key={f.key} label={f.label + (f.required ? " *" : "")} hint={mapping[f.key] ? `Original (${mapping[f.key]}): ${rec.raw[mapping[f.key]] || "∅"}` : f.hint || "Not mapped"}>
          <input className="input mono" value={v[f.key]} onChange={(e) => setV({ ...v, [f.key]: e.target.value })} /></Field>))}</div>
      {rec.errors.length > 0 && <div className="mt-3 space-y-0.5 text-xs">{rec.errors.map((e, i) => <div key={i} className={e.severity === "ERROR" ? "text-red-400" : "text-amber-500"}>{e.message}</div>)}</div>}
    </Modal>
  );
}
