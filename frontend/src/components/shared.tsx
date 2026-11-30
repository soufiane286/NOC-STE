import { useState } from "react";
import { api, ApiError, qs } from "../lib/api";
import { useApi } from "../lib/hooks";
import { OP_STATUSES, type AuditEntry, type OpStatus, type Page } from "../lib/types";
import { cx, Empty, ErrorBox, Field, fmtDate, human, Loading, Modal, Pagination, Spinner, StatusBadge, useToast } from "./ui";

/** Manual operational-status update (Administrator). */
export function StatusModal<T>({ open, onClose, url, current, onSaved }: {
  open: boolean; onClose: () => void; url: string; current: OpStatus; onSaved: (r: T) => void;
}) {
  const [status, setStatus] = useState<OpStatus>(current);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const save = async () => {
    setBusy(true);
    try {
      onSaved(await api.patch<T>(url, { status, status_note: note }));
      toast("ok", `Status set to ${human(status)}.`);
      onClose();
    } catch (e) {
      toast("err", (e as ApiError).message);
    } finally { setBusy(false); }
  };
  return (
    <Modal open={open} onClose={onClose} title="Update operational status"
      footer={<><button className="btn-secondary" onClick={onClose}>Cancel</button>
        <button className="btn-primary" onClick={save} disabled={busy}>{busy && <Spinner className="h-4 w-4 text-white" />}Save</button></>}>
      <div className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-3">
        {OP_STATUSES.map((s) => (
          <button key={s} onClick={() => setStatus(s)}
            className={cx("rounded-md border px-3 py-2.5 text-left", status === s ? "border-accent bg-accent/10" : "border-line hover:bg-panel2")}>
            <StatusBadge status={s} />
          </button>
        ))}
      </div>
      <Field label="Note (optional)" hint="Recorded as a manual report in the activity history.">
        <input className="input" maxLength={255} value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. Power issue reported by field team" />
      </Field>
    </Modal>
  );
}

export function ActivityList({ entityType, entityId }: { entityType: string; entityId: number }) {
  const [page, setPage] = useState(1);
  const { data, error, loading, reload } = useApi<Page<AuditEntry>>(
    `/api/activity${qs({ entity_type: entityType, entity_id: entityId, page, per_page: 20 })}`,
  );
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!data?.items.length) return <Empty title="No activity recorded" />;
  return (
    <div className="card">
      <ul className="divide-y divide-line">
        {data.items.map((a) => <ActivityRow key={a.id} a={a} />)}
      </ul>
      <Pagination page={data.page} pages={data.pages} total={data.total} onPage={setPage} />
    </div>
  );
}

export function ActivityRow({ a, showEntity }: { a: AuditEntry; showEntity?: boolean }) {
  const changes = a.changes ? Object.entries(a.changes) : [];
  return (
    <li className="px-4 py-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="rounded bg-panel2 px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wide">{human(a.action)}</span>
        {showEntity && <span className="text-sm"><span className="text-muted">{human(a.entity_type)}</span> {a.entity_label}</span>}
        <span className="text-sm">{a.username ?? "system"}</span>
        <span className="ml-auto text-xs text-muted">{fmtDate(a.created_at)}</span>
      </div>
      {changes.length > 0 && a.action !== "CREATE" && a.action !== "DELETE" && (
        <div className="mt-1.5 space-y-0.5 text-xs">
          {changes.map(([k, v]) => {
            const ch = v as { from?: unknown; to?: unknown } | unknown;
            const isDiff = ch && typeof ch === "object" && "to" in (ch as object);
            return (
              <div key={k} className="font-mono text-muted">
                <span className="text-fg/80">{k}</span>:{" "}
                {isDiff
                  ? <><span className="line-through opacity-70">{fmt((ch as { from: unknown }).from)}</span> → <span className="text-fg">{fmt((ch as { to: unknown }).to)}</span></>
                  : fmt(ch)}
              </div>
            );
          })}
        </div>
      )}
    </li>
  );
}

const fmt = (v: unknown) => (v === null || v === undefined || v === "" ? "∅" : String(v));

/** Map API field errors to a setter-friendly record. */
export function fieldErrors(e: unknown): Record<string, string> {
  const ae = e as ApiError;
  return ae?.fields && Object.keys(ae.fields).length ? ae.fields : {};
}
