import { useMemo, useState, type ReactNode } from "react";
import { CheckSquare, X } from "lucide-react";
import { api, ApiError } from "../lib/api";
import { cx, Spinner, useToast } from "./ui";

/** Selection state for a table: tick some rows, the whole page, or every matching record. */
export function useSelection(pageIds: number[]) {
  const [sel, setSel] = useState<Set<number>>(new Set());
  const key = pageIds.join(",");
  const allOnPage = pageIds.length > 0 && pageIds.every((id) => sel.has(id));
  const someOnPage = pageIds.some((id) => sel.has(id));
  return useMemo(() => ({
    selected: sel,
    count: sel.size,
    has: (id: number) => sel.has(id),
    toggle: (id: number) => setSel((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; }),
    togglePage: () => setSel((s) => {
      const n = new Set(s);
      if (allOnPage) pageIds.forEach((id) => n.delete(id)); else pageIds.forEach((id) => n.add(id));
      return n;
    }),
    setAll: (ids: number[]) => setSel(new Set(ids)),
    clear: () => setSel(new Set()),
    allOnPage, someOnPage,
  }), [sel, key, allOnPage, someOnPage]); // eslint-disable-line react-hooks/exhaustive-deps
}
export type Selection = ReturnType<typeof useSelection>;

export function SelectAllBox({ s }: { s: Selection }) {
  return (
    <input type="checkbox" aria-label="Select all on this page" className="h-4 w-4 accent-[rgb(var(--accent))]"
      checked={s.allOnPage} ref={(el) => { if (el) el.indeterminate = !s.allOnPage && s.someOnPage; }}
      onChange={s.togglePage} onClick={(e) => e.stopPropagation()} />
  );
}

export function RowBox({ s, id }: { s: Selection; id: number }) {
  return (
    <input type="checkbox" aria-label="Select row" className="h-4 w-4 accent-[rgb(var(--accent))]" checked={s.has(id)}
      onChange={() => s.toggle(id)} onClick={(e) => e.stopPropagation()} />
  );
}

/** Calls the bulk endpoint and reports what succeeded and what was refused (with reasons). */
export function useBulk(resource: string, onDone: () => void) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const run = async (action: string, ids: number[], extra: Record<string, unknown> = {}, label?: string) => {
    setBusy(true);
    try {
      const r = await api.post<{ done: number[]; failed: { id: number; error: string }[] }>(`/api/bulk/${resource}`, { action, ids, ...extra });
      if (r.done.length) toast("ok", `${label ?? "Done"}: ${r.done.length} record(s).`);
      if (r.failed.length) {
        const reasons = [...new Set(r.failed.map((f) => f.error))].slice(0, 3).join(" · ");
        toast("err", `${r.failed.length} record(s) skipped — ${reasons}`);
      }
      onDone();
      return r;
    } catch (e) {
      toast("err", (e as ApiError).message);
    } finally { setBusy(false); }
  };
  return { run, busy };
}

/** Sticky action bar shown while records are selected. */
export function SelectionBar({ s, total, pageCount, fetchAll, children, busy }: {
  s: Selection; total?: number; pageCount: number; fetchAll?: () => Promise<number[]>; children: ReactNode; busy?: boolean;
}) {
  const [loadingAll, setLoadingAll] = useState(false);
  if (!s.count) return null;
  const canSelectAll = fetchAll && total !== undefined && total > pageCount && s.allOnPage && s.count < total;
  return (
    <div className="sticky top-2 z-20 mx-3 my-2 flex flex-wrap items-center gap-2 rounded-xl border border-accent/40 bg-panel px-3 py-2 shadow-glow">
      <span className="flex items-center gap-1.5 text-sm font-semibold"><CheckSquare className="h-4 w-4 text-accent" />{s.count} selected</span>
      {canSelectAll && (
        <button className="text-xs font-semibold text-accent hover:underline" disabled={loadingAll}
          onClick={async () => { setLoadingAll(true); try { s.setAll(await fetchAll!()); } finally { setLoadingAll(false); } }}>
          {loadingAll ? "Selecting…" : `Select all ${total} matching`}
        </button>
      )}
      <span className="mx-1 h-5 w-px bg-line" />
      <div className={cx("flex flex-wrap items-center gap-1.5", busy && "pointer-events-none opacity-60")}>{children}</div>
      {busy && <Spinner className="h-4 w-4" />}
      <button className="btn-ghost ml-auto px-2 py-1 text-xs" onClick={s.clear}><X className="h-3.5 w-3.5" />Clear</button>
    </div>
  );
}

/** Fetch every id of a paginated list endpoint (for "select all matching"), up to 1000. */
export async function fetchAllIds(url: string): Promise<number[]> {
  const sep = url.includes("?") ? "&" : "?";
  const ids: number[] = [];
  for (let page = 1; page <= 5; page++) {
    const r = await api.get<{ items: { id: number }[]; pages: number }>(`${url}${sep}per_page=200&page=${page}`);
    ids.push(...r.items.map((x) => x.id));
    if (page >= r.pages) break;
  }
  return ids;
}

export function BulkSelect({ label, options, onPick }: { label: string; options: [string, string][]; onPick: (v: string) => void }) {
  return (
    <select className="input w-auto py-1 text-xs" value="" onChange={(e) => e.target.value && onPick(e.target.value)}>
      <option value="">{label}…</option>
      {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
    </select>
  );
}
