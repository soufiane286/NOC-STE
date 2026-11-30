import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { AlertTriangle, CheckCircle2, ChevronLeft, ChevronRight, Inbox, Loader2, X, XCircle } from "lucide-react";
import type { OpStatus } from "../lib/types";

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");
export const human = (s: string) => s.replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase());

export function fmtDate(iso: string | null | undefined, withTime = true) {
  if (!iso) return "—";
  const d = new Date(iso);
  return withTime
    ? d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
    : d.toLocaleDateString(undefined, { dateStyle: "medium" });
}

// ---------------------------------------------------------------- status

const STATUS_STYLE: Record<OpStatus, { dot: string; text: string; bg: string }> = {
  OPERATIONAL: { dot: "bg-emerald-500", text: "text-emerald-500", bg: "bg-emerald-500/10" },
  DEGRADED: { dot: "bg-amber-500", text: "text-amber-500", bg: "bg-amber-500/10" },
  DOWN: { dot: "bg-red-500", text: "text-red-500", bg: "bg-red-500/10" },
  MAINTENANCE: { dot: "bg-sky-500", text: "text-sky-500", bg: "bg-sky-500/10" },
  UNKNOWN: { dot: "bg-slate-500", text: "text-muted", bg: "bg-slate-500/10" },
};
export const STATUS_HEX: Record<OpStatus, string> = {
  OPERATIONAL: "#10b981", DEGRADED: "#f59e0b", DOWN: "#ef4444", MAINTENANCE: "#0ea5e9", UNKNOWN: "#64748b",
};

export function StatusBadge({ status, source }: { status: OpStatus; source?: "MANUAL" | "AUTOMATIC" }) {
  const s = STATUS_STYLE[status] ?? STATUS_STYLE.UNKNOWN;
  return (
    <span className={cx("inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-medium", s.bg, s.text)}
      title={source === "MANUAL" ? "Manually reported status" : source === "AUTOMATIC" ? "Automatically monitored" : undefined}>
      <span className={cx("h-1.5 w-1.5 rounded-full", s.dot)} />
      {human(status)}
      {source && <span className="opacity-60 font-mono text-[9px] tracking-wide">{source === "MANUAL" ? "MAN" : "AUTO"}</span>}
    </span>
  );
}

export function TypeChip({ code, color }: { code: string; color?: string | null }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded border border-line bg-panel2 px-1.5 py-0.5 font-mono text-[11px]">
      <span className="h-2 w-2 rounded-sm" style={{ background: color || "#64748b" }} />
      {code}
    </span>
  );
}

// ---------------------------------------------------------------- feedback

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cx("animate-spin text-muted", className ?? "h-5 w-5")} />;
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-16 text-muted">
      <Spinner /> {label}
    </div>
  );
}

export function Empty({ title, hint, action }: { title: string; hint?: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 py-14 text-center">
      <span className="mb-1 flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-accent/20 to-accent2/20 text-accent ring-1 ring-accent/20"><Inbox className="h-6 w-6" /></span>
      <div className="font-semibold">{title}</div>
      {hint && <div className="max-w-sm text-muted text-sm">{hint}</div>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function ErrorBox({ error, onRetry }: { error: { message: string } | null; onRetry?: () => void }) {
  if (!error) return null;
  return (
    <div className="flex items-center gap-3 rounded-md border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-400">
      <XCircle className="h-4 w-4 shrink-0" />
      <span className="flex-1">{error.message}</span>
      {onRetry && <button className="btn-ghost py-1" onClick={onRetry}>Retry</button>}
    </div>
  );
}

// ---------------------------------------------------------------- toasts

type Toast = { id: number; kind: "ok" | "err"; text: string };
const ToastCtx = createContext<(kind: Toast["kind"], text: string) => void>(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((kind: Toast["kind"], text: string) => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x, { id, kind, text }]);
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), kind === "err" ? 7000 : 3500);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="fixed bottom-4 right-4 z-[60] flex w-80 flex-col gap-2">
        {items.map((t) => (
          <div key={t.id} className={cx("card !bg-panel flex items-start gap-2 px-3 py-2.5 shadow-xl text-sm",
            t.kind === "ok" ? "border-emerald-500/40" : "border-red-500/40")}>
            {t.kind === "ok" ? <CheckCircle2 className="mt-0.5 h-4 w-4 text-emerald-500" /> : <XCircle className="mt-0.5 h-4 w-4 text-red-500" />}
            <span className="flex-1">{t.text}</span>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

// ---------------------------------------------------------------- modal / confirm

export function Modal({ open, onClose, title, children, footer, wide }: {
  open: boolean; onClose: () => void; title: string; children: ReactNode; footer?: ReactNode; wide?: boolean;
}) {
  useEffect(() => {
    if (!open) return;
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/55 p-4 pt-[8vh] backdrop-blur-sm"
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={cx("card w-full overflow-hidden !bg-panel shadow-2xl", wide ? "max-w-3xl" : "max-w-lg")} role="dialog" aria-modal>
        <div className="h-1 bg-brand" />
        <div className="flex items-center justify-between border-b border-line/70 px-5 py-3.5">
          <h2 className="text-[15px] font-bold">{title}</h2>
          <button className="btn-ghost p-1" onClick={onClose} aria-label="Close"><X className="h-4 w-4" /></button>
        </div>
        <div className="px-5 py-4">{children}</div>
        {footer && <div className="flex justify-end gap-2 border-t border-line/70 bg-panel2/40 px-5 py-3">{footer}</div>}
      </div>
    </div>
  );
}

export function Confirm({ open, title, message, confirmLabel = "Delete", danger = true, busy, onConfirm, onClose }: {
  open: boolean; title: string; message: ReactNode; confirmLabel?: string; danger?: boolean; busy?: boolean;
  onConfirm: () => void; onClose: () => void;
}) {
  return (
    <Modal open={open} onClose={onClose} title={title}
      footer={<>
        <button className="btn-secondary" onClick={onClose} disabled={busy}>Cancel</button>
        <button className={danger ? "btn-danger" : "btn-primary"} onClick={onConfirm} disabled={busy}>
          {busy && <Spinner className="h-4 w-4 text-white" />} {confirmLabel}
        </button>
      </>}>
      <div className="flex gap-3">
        {danger && <AlertTriangle className="h-5 w-5 shrink-0 text-amber-500" />}
        <div className="text-sm text-muted">{message}</div>
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------- form fields

export function Field({ label, error, children, className, hint }: {
  label: string; error?: string; children: ReactNode; className?: string; hint?: string;
}) {
  return (
    <label className={cx("block", className)}>
      <span className="label">{label}</span>
      {children}
      {error ? <span className="mt-1 block text-xs text-red-400">{error}</span>
        : hint ? <span className="mt-1 block text-xs text-muted">{hint}</span> : null}
    </label>
  );
}

// ---------------------------------------------------------------- tables

export function Pagination({ page, pages, total, onPage }: { page: number; pages: number; total: number; onPage: (p: number) => void }) {
  if (total === 0) return null;
  return (
    <div className="flex items-center justify-between border-t border-line px-3 py-2.5 text-xs text-muted">
      <span>{total} record{total === 1 ? "" : "s"}</span>
      <div className="flex items-center gap-2">
        <button className="btn-ghost p-1" disabled={page <= 1} onClick={() => onPage(page - 1)} aria-label="Previous"><ChevronLeft className="h-4 w-4" /></button>
        <span>Page {page} of {Math.max(1, pages)}</span>
        <button className="btn-ghost p-1" disabled={page >= pages} onClick={() => onPage(page + 1)} aria-label="Next"><ChevronRight className="h-4 w-4" /></button>
      </div>
    </div>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-[26px] font-extrabold leading-tight tracking-tight">{title}</h1>
        <div className="mt-1.5 h-1 w-12 rounded-full bg-brand" />
        {subtitle && <div className="mt-2 max-w-3xl text-sm text-muted">{subtitle}</div>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

export function KV({ label, value, mono }: { label: string; value: ReactNode; mono?: boolean }) {
  return (
    <div className="grid grid-cols-[140px_1fr] gap-3 border-b border-line/60 py-2 last:border-0">
      <dt className="text-muted text-xs pt-0.5">{label}</dt>
      <dd className={cx(mono && "mono", "break-words")}>{value === null || value === undefined || value === "" ? <span className="text-muted">—</span> : value}</dd>
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: {
  tabs: { id: T; label: string; disabled?: string; count?: number }[]; value: T; onChange: (t: T) => void;
}) {
  return (
    <div className="mb-5 flex w-fit max-w-full gap-1 overflow-x-auto rounded-xl border border-line/70 bg-panel/70 p-1 backdrop-blur">
      {tabs.map((t) => (
        <button key={t.id} disabled={!!t.disabled} title={t.disabled}
          onClick={() => onChange(t.id)}
          className={cx("flex items-center whitespace-nowrap rounded-lg px-3 py-1.5 text-[13px] font-medium transition-all",
            value === t.id ? "bg-brand text-white shadow-glow" : "text-muted hover:bg-panel2 hover:text-fg",
            t.disabled && "cursor-not-allowed opacity-40 hover:text-muted")}>
          {t.label}
          {t.count !== undefined && <span className={cx("ml-1.5 rounded-full px-1.5 text-[10.5px] font-semibold",
            value === t.id ? "bg-white/25 text-white" : "bg-panel2 text-muted")}>{t.count}</span>}
        </button>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- generic state pills

const TONES: Record<string, string> = {
  green: "bg-emerald-500/10 text-emerald-500 border-emerald-500/30",
  amber: "bg-amber-500/10 text-amber-500 border-amber-500/30",
  red: "bg-red-500/10 text-red-400 border-red-500/30",
  blue: "bg-sky-500/10 text-sky-400 border-sky-500/30",
  violet: "bg-violet-500/10 text-violet-400 border-violet-500/30",
  gray: "bg-slate-500/10 text-muted border-line",
  orange: "bg-orange-500/10 text-orange-400 border-orange-500/30",
};
const STATE_TONE: Record<string, string> = {
  FREE: "green", AVAILABLE: "green", ACTIVE: "green", ASSIGNED: "blue", RESERVED: "amber", PENDING_APPROVAL: "amber",
  CORRECTION_REQUESTED: "orange", OUT_OF_SERVICE: "gray", NEEDS_VALIDATION: "violet", REJECTED: "red", CANCELLED: "gray",
  EXPIRED: "gray", RELEASED: "gray", TERMINATED: "gray", SUSPENDED: "amber", PENDING: "amber", DEPRECATED: "gray",
  OPEN: "red", IN_PROGRESS: "amber", RESOLVED: "green", CLOSED: "gray", SCHEDULED: "blue", COMPLETED: "green",
  P1: "red", P2: "orange", P3: "amber", P4: "gray", VALID: "green", WARNING: "amber", ERROR: "red", DUPLICATE: "violet",
  IMPORTED: "blue", SKIPPED: "gray", STAGED: "amber", VALIDATED: "blue", COMMITTED: "green", UP: "green", DOWN: "red",
  GATEWAY: "violet", NETWORK: "gray", BROADCAST: "gray",
};
export const TONE_HEX: Record<string, string> = {
  green: "#10b981", amber: "#f59e0b", red: "#ef4444", blue: "#38bdf8", violet: "#a78bfa", gray: "#64748b", orange: "#fb923c",
};
export const stateHex = (s: string) => TONE_HEX[STATE_TONE[s] ?? "gray"];

export function Pill({ value, tone, label }: { value: string; tone?: string; label?: string }) {
  return (
    <span className={cx("inline-flex items-center whitespace-nowrap rounded border px-1.5 py-0.5 text-[10.5px] font-medium uppercase tracking-wide",
      TONES[tone ?? STATE_TONE[value] ?? "gray"])}>{label ?? value.replace(/_/g, " ")}</span>
  );
}

export function Bar({ pct, tone }: { pct: number; tone?: string }) {
  const color = tone ?? (pct >= 90 ? "#ef4444" : pct >= 75 ? "#f59e0b" : "rgb(var(--accent))");
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-panel2">
      <div className="h-full rounded-full" style={{ width: `${Math.min(100, pct)}%`, background: color }} />
    </div>
  );
}

// ---------------------------------------------------------------- KPI tile

const TILE_TONES: Record<string, string> = {
  brand: "from-accent to-accent2", violet: "from-violet-500 to-fuchsia-500", blue: "from-blue-500 to-cyan-400",
  green: "from-emerald-500 to-teal-400", amber: "from-amber-400 to-orange-500", red: "from-rose-500 to-red-500",
  pink: "from-pink-500 to-rose-400", sky: "from-sky-500 to-indigo-500", lime: "from-lime-400 to-emerald-500",
};

export function KpiTile({ label, value, icon: Icon, tone = "brand", sub }: { label: string; value: ReactNode; icon: typeof Inbox; tone?: string; sub?: ReactNode }) {
  return (
    <div className="card card-hover group relative overflow-hidden p-4">
      <div className={cx("pointer-events-none absolute -right-6 -top-6 h-20 w-20 rounded-full bg-gradient-to-br opacity-20 blur-xl transition-opacity group-hover:opacity-40", TILE_TONES[tone])} />
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="truncate text-[11px] font-semibold uppercase tracking-wider text-muted">{label}</div>
          <div className="mt-1 text-[28px] font-extrabold leading-none tabular-nums tracking-tight">{value}</div>
          {sub && <div className="mt-1.5 truncate text-[11px] text-muted">{sub}</div>}
        </div>
        <span className={cx("icon-chip bg-gradient-to-br text-white shadow-lg", TILE_TONES[tone])}><Icon className="h-[18px] w-[18px]" /></span>
      </div>
    </div>
  );
}
