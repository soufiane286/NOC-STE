import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import {
  AlertOctagon, AlertTriangle, ArrowDown, ArrowRight, ArrowUp, Boxes, Building2, Cable, CalendarClock, Check, Cpu, Eye, EyeOff,
  Globe2, GripVertical, Info, LayoutGrid, Link2, MapPin, Network, Plus, Radio, RefreshCw, RotateCcw, Router, Server, Share2,
  ShieldAlert, SlidersHorizontal, Tags, Users, Waypoints, X,
} from "lucide-react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import { useAuth } from "../lib/auth";
import { useCrumbs } from "../components/Layout";
import { cx, ErrorBox, fmtDate, human, KpiTile, Loading, Pill, STATUS_HEX, stateHex, StatusBadge } from "../components/ui";
import type { AuditEntry, OpStatus, Reservation } from "../lib/types";

interface Dash {
  scope: { site: { id: number; code: string; name: string } | null; generated_at: string };
  totals: Record<string, number>;
  equipment_by_type: { id: number; code: string; name: string; color: string | null; count: number }[];
  equipment_by_site: { id: number; code: string; name: string; count: number; kind: "site" | "location" }[];
  equipment_status: { status: OpStatus; count: number }[];
  site_status: { status: OpStatus; count: number }[];
  status_sources: { manual: number; automatic: number };
  port_utilisation: { status: string; count: number }[];
  vlan_utilisation: { status: string; count: number }[];
  client_distribution: { service_type: string; count: number }[];
  alerts: { level: "critical" | "warning" | "info"; kind: string; text: string; link: string; source?: string }[];
  recent_reservations: Reservation[];
  pending_approvals: Reservation[];
  recent_activity: AuditEntry[];
}

// ---------------------------------------------------------------- KPI tiles

type Tile = { key: string; label: string; to: (q: string) => string; icon: typeof Info; tone: string; group: string };
const TILES: Tile[] = [
  { key: "sites", label: "Sites", to: () => "/sites", icon: Building2, tone: "brand", group: "Infrastructure" },
  { key: "equipment", label: "Equipment", to: (q) => `/equipment?${q}`, icon: Server, tone: "violet", group: "Infrastructure" },
  { key: "pe", label: "PE", to: (q) => `/equipment?type=PE&${q}`, icon: Router, tone: "blue", group: "Infrastructure" },
  { key: "agg", label: "AGG", to: (q) => `/equipment?type=AGG&${q}`, icon: Waypoints, tone: "sky", group: "Infrastructure" },
  { key: "itn", label: "ITN", to: (q) => `/equipment?type=ITN&${q}`, icon: Radio, tone: "green", group: "Infrastructure" },
  { key: "rax", label: "RAX", to: (q) => `/equipment?type=RAX&${q}`, icon: Cpu, tone: "lime", group: "Infrastructure" },
  { key: "routers_switches", label: "Routers & switches", to: (q) => `/equipment?type=ROUTER,SWITCH&${q}`, icon: Share2, tone: "pink", group: "Infrastructure" },
  { key: "servers", label: "Servers", to: (q) => `/equipment?type=SERVER&${q}`, icon: Server, tone: "amber", group: "Infrastructure" },
  { key: "interfaces", label: "Interfaces", to: (q) => `/interfaces?${q}`, icon: Cable, tone: "brand", group: "Resources" },
  { key: "free_ports", label: "Free ports", to: (q) => `/interfaces?allocation_status=FREE&${q}`, icon: Cable, tone: "green", group: "Resources" },
  { key: "reserved_ports", label: "Reserved ports", to: (q) => `/interfaces?allocation_status=RESERVED&${q}`, icon: CalendarClock, tone: "amber", group: "Resources" },
  { key: "assigned_ports", label: "Assigned ports", to: (q) => `/interfaces?allocation_status=ASSIGNED&${q}`, icon: Link2, tone: "blue", group: "Resources" },
  { key: "available_vlans", label: "Available VLANs", to: () => "/vlans", icon: Tags, tone: "lime", group: "Resources" },
  { key: "clients", label: "Clients", to: () => "/clients", icon: Users, tone: "violet", group: "Operations" },
  { key: "active_connections", label: "Active connections", to: () => "/clients", icon: Boxes, tone: "sky", group: "Operations" },
  { key: "active_reservations", label: "Active reservations", to: () => "/reservations?status=PENDING_APPROVAL", icon: CalendarClock, tone: "pink", group: "Operations" },
  { key: "open_incidents", label: "Open incidents", to: () => "/incidents", icon: ShieldAlert, tone: "red", group: "Operations" },
  { key: "network_links", label: "Network links", to: () => "/topology", icon: Network, tone: "sky", group: "Operations" },
];
const DEFAULT_KPIS = TILES.filter((t) => !["interfaces", "network_links"].includes(t.key)).map((t) => t.key);

// ---------------------------------------------------------------- widgets & layout

type WidgetId = "hero" | "kpis" | "alerts" | "approvals" | "recent_res" | "status" | "ports" | "vlans" | "by_type" | "by_site" | "services" | "activity";
type Size = 1 | 2 | 3;
interface WidgetCfg { id: WidgetId; size: Size; hidden?: boolean }
interface Prefs { widgets: WidgetCfg[]; kpis: string[]; refresh: number; site_id: number | null }

const WIDGETS: Record<WidgetId, { title: string; hint: string; size: Size }> = {
  hero: { title: "Welcome & health", hint: "Greeting, health figures and shortcuts", size: 3 },
  kpis: { title: "Key figures", hint: "Counters you choose", size: 3 },
  alerts: { title: "Operational alerts", hint: "Down/degraded devices, P1 incidents, expiries", size: 1 },
  approvals: { title: "Pending approvals", hint: "Submissions waiting for you", size: 1 },
  recent_res: { title: "Recent reservations", hint: "Latest client access requests", size: 1 },
  status: { title: "Infrastructure status", hint: "Equipment and site status", size: 1 },
  ports: { title: "Port utilisation", hint: "Free / reserved / assigned ports", size: 1 },
  vlans: { title: "VLAN utilisation", hint: "VLAN inventory states", size: 1 },
  by_type: { title: "Equipment by category", hint: "Click a bar to open the list", size: 1 },
  by_site: { title: "Equipment by site", hint: "Click a bar to focus the dashboard on a site", size: 1 },
  services: { title: "Active accesses by service", hint: "PRI, VPLS, Ethernet…", size: 1 },
  activity: { title: "Recent activity", hint: "Latest infrastructure changes", size: 3 },
};
const DEFAULT_ORDER: WidgetId[] = ["hero", "kpis", "alerts", "approvals", "recent_res", "status", "ports", "vlans", "by_type", "by_site", "services", "activity"];
const DEFAULT_PREFS: Prefs = { widgets: DEFAULT_ORDER.map((id) => ({ id, size: WIDGETS[id].size })), kpis: DEFAULT_KPIS, refresh: 60, site_id: null };
const LS_KEY = "noc-ste.dashboard";

function normalise(p: Partial<Prefs> | null | undefined): Prefs {
  const known = new Set(DEFAULT_ORDER);
  const ws = (p?.widgets ?? []).filter((w) => known.has(w.id)).map((w) => ({ id: w.id, size: ([1, 2, 3].includes(w.size) ? w.size : WIDGETS[w.id].size) as Size, hidden: !!w.hidden }));
  for (const id of DEFAULT_ORDER) if (!ws.some((w) => w.id === id)) ws.push({ id, size: WIDGETS[id].size, hidden: false });
  const tileKeys = new Set(TILES.map((t) => t.key));
  return {
    widgets: ws,
    kpis: Array.isArray(p?.kpis) ? p!.kpis.filter((k) => tileKeys.has(k)) : DEFAULT_KPIS,
    refresh: [0, 30, 60, 300].includes(Number(p?.refresh)) ? Number(p!.refresh) : 60,
    site_id: typeof p?.site_id === "number" ? p.site_id : null,
  };
}

function usePrefs() {
  const [prefs, setPrefs] = useState<Prefs>(() => {
    try { return normalise(JSON.parse(localStorage.getItem(LS_KEY) ?? "null")); } catch { return DEFAULT_PREFS; }
  });
  const timer = useRef<number>();
  useEffect(() => {  // server copy follows the user across browsers
    api.get<{ dashboard?: Partial<Prefs> }>("/api/auth/preferences").then((r) => { if (r.dashboard) setPrefs(normalise(r.dashboard)); }).catch(() => {});
  }, []);
  const update = useCallback((fn: (p: Prefs) => Prefs) => {
    setPrefs((cur) => {
      const next = normalise(fn(cur));
      try { localStorage.setItem(LS_KEY, JSON.stringify(next)); } catch { /* ignore */ }
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => api.put("/api/auth/preferences", { dashboard: next }).catch(() => {}), 700);
      return next;
    });
  }, []);
  return [prefs, update] as const;
}

const SPAN: Record<Size, string> = { 1: "xl:col-span-1", 2: "md:col-span-2 xl:col-span-2", 3: "md:col-span-2 xl:col-span-3" };

// ---------------------------------------------------------------- page

export default function Dashboard() {
  useCrumbs([{ label: "NOC Dashboard" }]);
  const [prefs, update] = usePrefs();
  const [editing, setEditing] = useState(false);
  const [kpiPicker, setKpiPicker] = useState(false);
  const url = `/api/dashboard${prefs.site_id ? `?site_id=${prefs.site_id}` : ""}`;
  const { data, error, loading, reload } = useApi<Dash>(url);
  const sites = useApi<{ id: number; code: string; name: string }[]>("/api/sites/options");
  const [dragId, setDragId] = useState<WidgetId | null>(null);
  const [overId, setOverId] = useState<WidgetId | null>(null);

  // auto-refresh (paused while customising or when the tab is hidden)
  useEffect(() => {
    if (!prefs.refresh || editing) return;
    const t = window.setInterval(() => { if (document.visibilityState === "visible") reload(); }, prefs.refresh * 1000);
    return () => window.clearInterval(t);
  }, [prefs.refresh, editing, reload]);

  // a stored site that no longer exists falls back to all sites
  useEffect(() => { if (error?.status === 404 && prefs.site_id) update((p) => ({ ...p, site_id: null })); }, [error, prefs.site_id, update]);

  const move = (id: WidgetId, to: number) => update((p) => {
    const ws = [...p.widgets]; const from = ws.findIndex((w) => w.id === id);
    if (from < 0 || to < 0 || to >= ws.length) return p;
    const [w] = ws.splice(from, 1); ws.splice(to, 0, w); return { ...p, widgets: ws };
  });
  const setW = (id: WidgetId, patch: Partial<WidgetCfg>) => update((p) => ({ ...p, widgets: p.widgets.map((w) => (w.id === id ? { ...w, ...patch } : w)) }));
  const hidden = prefs.widgets.filter((w) => w.hidden);
  const siteQ = prefs.site_id ? `site_id=${prefs.site_id}` : "";

  return (
    <>
      {/* toolbar */}
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="flex items-center gap-2 rounded-xl border border-line/70 bg-panel/70 px-2.5 py-1.5 backdrop-blur">
          <MapPin className="h-4 w-4 text-accent" />
          <select className="bg-transparent text-sm font-semibold outline-none" value={prefs.site_id ?? ""}
            onChange={(e) => update((p) => ({ ...p, site_id: e.target.value ? Number(e.target.value) : null }))}>
            <option value="">All sites</option>
            {sites.data?.map((s) => <option key={s.id} value={s.id}>{s.code} — {s.name}</option>)}
          </select>
        </div>
        <div className="flex items-center gap-2 rounded-xl border border-line/70 bg-panel/70 px-2.5 py-1.5 text-sm backdrop-blur">
          <RefreshCw className={cx("h-4 w-4 text-accent", loading && "animate-spin")} />
          <select className="bg-transparent font-semibold outline-none" value={prefs.refresh} onChange={(e) => update((p) => ({ ...p, refresh: Number(e.target.value) }))}>
            <option value={0}>Auto-refresh off</option><option value={30}>Every 30 s</option><option value={60}>Every minute</option><option value={300}>Every 5 min</option>
          </select>
        </div>
        <button className="btn-ghost px-2.5 py-1.5 text-xs" onClick={reload} title="Refresh now"><RefreshCw className="h-3.5 w-3.5" />
          {data ? `Updated ${new Date(data.scope.generated_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}` : "Refresh"}</button>
        <div className="ml-auto flex gap-2">
          {editing && <>
            <button className="btn-secondary py-1.5 text-xs" onClick={() => setKpiPicker(true)}><LayoutGrid className="h-3.5 w-3.5" />Key figures</button>
            <button className="btn-secondary py-1.5 text-xs" onClick={() => update(() => ({ ...DEFAULT_PREFS, site_id: prefs.site_id, refresh: prefs.refresh }))}><RotateCcw className="h-3.5 w-3.5" />Reset layout</button>
          </>}
          <button className={cx(editing ? "btn-primary" : "btn-secondary", "py-1.5 text-xs")} onClick={() => setEditing((e) => !e)}>
            {editing ? <><Check className="h-3.5 w-3.5" />Done</> : <><SlidersHorizontal className="h-3.5 w-3.5" />Customise</>}
          </button>
        </div>
      </div>

      {data?.scope.site && (
        <div className="mb-4 flex items-center gap-2 rounded-xl border border-accent/40 bg-accent/10 px-4 py-2 text-sm">
          <MapPin className="h-4 w-4 text-accent" />Showing <b>{data.scope.site.code} — {data.scope.site.name}</b> only.
          <Link className="text-accent hover:underline" to={`/sites/${data.scope.site.id}`}>Open site</Link>
          <button className="btn-ghost ml-auto px-2 py-1 text-xs" onClick={() => update((p) => ({ ...p, site_id: null }))}><X className="h-3.5 w-3.5" />All sites</button>
        </div>
      )}

      {editing && (
        <div className="mb-4 rounded-xl border border-dashed border-accent/50 bg-accent/5 p-3 text-sm">
          <div className="mb-2 flex items-center gap-2 font-semibold"><SlidersHorizontal className="h-4 w-4 text-accent" />Customising — drag cards to reorder, choose a width (S / M / L), hide what you don't need.</div>
          {hidden.length > 0 ? (
            <div className="flex flex-wrap items-center gap-2"><span className="text-xs text-muted">Hidden cards:</span>
              {hidden.map((w) => <button key={w.id} className="btn-secondary py-1 text-xs" onClick={() => setW(w.id, { hidden: false })}><Plus className="h-3.5 w-3.5" />{WIDGETS[w.id].title}</button>)}
            </div>
          ) : <div className="text-xs text-muted">All cards are visible. Your layout is saved to your account automatically.</div>}
        </div>
      )}

      {error && error.status !== 404 ? <ErrorBox error={error} onRetry={reload} /> : !data ? <Loading /> : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {prefs.widgets.filter((w) => !w.hidden).map((w, idx) => (
            <div key={w.id} className={cx(SPAN[w.size], "relative min-w-0 transition-transform", editing && "cursor-grab pt-9", dragId === w.id && "opacity-40",
              overId === w.id && dragId !== w.id && "rounded-2xl ring-2 ring-accent ring-offset-2 ring-offset-bg")}
              draggable={editing}
              onDragStart={(e) => { setDragId(w.id); e.dataTransfer.effectAllowed = "move"; }}
              onDragOver={(e) => { if (dragId) { e.preventDefault(); setOverId(w.id); } }}
              onDragLeave={() => setOverId((o) => (o === w.id ? null : o))}
              onDrop={(e) => { e.preventDefault(); if (dragId && dragId !== w.id) move(dragId, prefs.widgets.findIndex((x) => x.id === w.id)); setDragId(null); setOverId(null); }}
              onDragEnd={() => { setDragId(null); setOverId(null); }}>
              {editing && <EditBar w={w} first={idx === 0} last={idx === prefs.widgets.filter((x) => !x.hidden).length - 1}
                onSize={(size) => setW(w.id, { size })} onHide={() => setW(w.id, { hidden: true })}
                onUp={() => move(w.id, prefs.widgets.findIndex((x) => x.id === w.id) - 1)} onDown={() => move(w.id, prefs.widgets.findIndex((x) => x.id === w.id) + 1)} />}
              <div className={cx(editing && "pointer-events-none select-none")}>
                <WidgetBody id={w.id} data={data} prefs={prefs} siteQ={siteQ} focusSite={(id) => update((p) => ({ ...p, site_id: id }))} />
              </div>
            </div>
          ))}
        </div>
      )}
      {kpiPicker && <KpiPicker selected={prefs.kpis} onClose={() => setKpiPicker(false)} onChange={(kpis) => update((p) => ({ ...p, kpis }))} />}
    </>
  );
}

function EditBar({ w, onSize, onHide, onUp, onDown, first, last }: { w: WidgetCfg; onSize: (s: Size) => void; onHide: () => void; onUp: () => void; onDown: () => void; first: boolean; last: boolean }) {
  return (
    <div className="absolute inset-x-0 top-0 z-10 flex items-center gap-1 rounded-lg border border-accent/50 bg-panel px-2 py-1 text-xs shadow-glow">
      <GripVertical className="h-4 w-4 text-muted" /><span className="mr-auto truncate font-semibold">{WIDGETS[w.id].title}</span>
      <div className="flex rounded-md bg-panel2 p-0.5">
        {([1, 2, 3] as Size[]).map((s) => (
          <button key={s} onClick={() => onSize(s)} title={`${["", "One", "Two", "Three"][s]} column${s > 1 ? "s" : ""} wide`}
            className={cx("rounded px-1.5 font-bold", w.size === s ? "bg-brand text-white" : "text-muted hover:text-fg")}>{["", "S", "M", "L"][s]}</button>))}
      </div>
      <button className="btn-ghost p-1" disabled={first} onClick={onUp} title="Move earlier"><ArrowUp className="h-3.5 w-3.5" /></button>
      <button className="btn-ghost p-1" disabled={last} onClick={onDown} title="Move later"><ArrowDown className="h-3.5 w-3.5" /></button>
      <button className="btn-ghost p-1" onClick={onHide} title="Hide"><EyeOff className="h-3.5 w-3.5" /></button>
    </div>
  );
}

function KpiPicker({ selected, onChange, onClose }: { selected: string[]; onChange: (k: string[]) => void; onClose: () => void }) {
  const groups = [...new Set(TILES.map((t) => t.group))];
  const toggle = (k: string) => onChange(selected.includes(k) ? selected.filter((x) => x !== k) : [...selected, k]);
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/55 p-4 pt-[10vh] backdrop-blur-sm" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="card w-full max-w-2xl !bg-panel p-5 shadow-2xl">
        <div className="mb-1 flex items-center justify-between"><h2 className="text-[15px] font-bold">Choose key figures</h2><button className="btn-ghost p-1" onClick={onClose}><X className="h-4 w-4" /></button></div>
        <p className="mb-4 text-sm text-muted">Shown in the order you tick them. Click a selected tile again to remove it.</p>
        {groups.map((g) => (
          <div key={g} className="mb-3">
            <div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-muted">{g}</div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              {TILES.filter((t) => t.group === g).map((t) => {
                const on = selected.includes(t.key);
                return (
                  <button key={t.key} onClick={() => toggle(t.key)} className={cx("flex items-center gap-2 rounded-lg border px-2.5 py-2 text-left text-sm transition-all",
                    on ? "border-accent bg-accent/10 font-semibold" : "border-line/70 text-muted hover:border-accent/40")}>
                    <t.icon className="h-4 w-4" /><span className="flex-1">{t.label}</span>{on ? <Eye className="h-3.5 w-3.5 text-accent" /> : <EyeOff className="h-3.5 w-3.5" />}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
        <div className="flex justify-between pt-2"><button className="btn-ghost text-xs" onClick={() => onChange(DEFAULT_KPIS)}>Restore defaults</button><button className="btn-primary" onClick={onClose}>Done</button></div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- widget bodies

const ENTITY_LINK: Record<string, string> = { site: "/sites/", equipment: "/equipment/", client: "/clients/", incident: "/incidents/", subnet: "/ipam/subnets/", vlan_scope: "/vlans/" };

function WidgetBody({ id, data, prefs, siteQ, focusSite }: { id: WidgetId; data: Dash; prefs: Prefs; siteQ: string; focusSite: (id: number) => void }) {
  const nav = useNavigate();
  const t = data.totals;
  switch (id) {
    case "hero": return <Hero data={data} />;
    case "kpis": {
      const tiles = prefs.kpis.map((k) => TILES.find((x) => x.key === k)).filter(Boolean) as Tile[];
      if (!tiles.length) return <Panel title="Key figures"><div className="py-6 text-center text-sm text-muted">No figures selected — use Customise → Key figures.</div></Panel>;
      return (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 2xl:grid-cols-8">
          {tiles.map((tile) => (
            <Link key={tile.key} to={tile.to(siteQ)}><KpiTile label={tile.label} value={t[tile.key] ?? 0} icon={tile.icon} tone={tile.tone}
              sub={tile.key === "free_ports" ? `of ${t.interfaces ?? 0} interfaces` : tile.key === "available_vlans" ? `of ${t.vlans_total ?? 0} in inventory` : undefined} /></Link>
          ))}
        </div>
      );
    }
    case "alerts": return (
      <Panel title="Operational alerts" note={`${data.alerts.length} item(s)`}>
        {!data.alerts.length ? <Calm text="No alerts. Everything recorded looks fine." /> : (
          <ul className="max-h-80 space-y-1.5 overflow-y-auto">{data.alerts.map((a, i) => (
            <li key={i}><Link to={a.link} className="flex items-start gap-2 rounded-lg px-2 py-1.5 text-sm hover:bg-panel2">
              {a.level === "critical" ? <AlertOctagon className="mt-0.5 h-4 w-4 shrink-0 text-red-500" /> : a.level === "warning" ? <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-500" /> : <Info className="mt-0.5 h-4 w-4 shrink-0 text-sky-400" />}
              <span>{a.text}{a.source === "MANUAL" && <span className="ml-1 text-[10px] text-muted">(manual report)</span>}</span></Link></li>))}</ul>
        )}
      </Panel>
    );
    case "approvals": return (
      <Panel title="Pending approvals" note={`${t.pending_approvals_for_me} for you`} action={<Link to="/approvals" className="text-xs text-accent">Open</Link>}>
        {!data.pending_approvals.length ? <Calm text="Nothing waiting for your decision." /> : (
          <ul className="divide-y divide-line/70">{data.pending_approvals.map((r) => (
            <li key={r.id}><Link to={`/reservations/${r.id}`} className="flex items-center gap-2 py-2 text-sm hover:text-accent">
              <span className="mono text-xs">{r.reference}</span><span className="flex-1 truncate">{r.client_label}</span><span className="text-xs text-muted">{r.submitted_by.username}</span></Link></li>))}</ul>
        )}
      </Panel>
    );
    case "recent_res": return (
      <Panel title="Recent reservations" action={<Link to="/reservations" className="text-xs text-accent">All</Link>}>
        {!data.recent_reservations.length ? <Calm text="No reservations yet." /> : (
          <ul className="divide-y divide-line/70">{data.recent_reservations.map((r) => (
            <li key={r.id}><Link to={`/reservations/${r.id}`} className="flex items-center gap-2 py-2 text-sm hover:text-accent">
              <span className="flex-1 truncate">{r.client_label}<span className="block text-xs text-muted">{r.equipment?.name} {r.interface?.name}</span></span><Pill value={r.status} /></Link></li>))}</ul>
        )}
      </Panel>
    );
    case "status": return (
      <Panel title="Infrastructure status" note="manual reports">
        <div className="text-xs font-medium text-muted">Equipment</div><StatusBar rows={data.equipment_status} to={(s) => `/equipment?status=${s}&${siteQ}`} />
        <div className="mt-4 text-xs font-medium text-muted">Sites</div><StatusBar rows={data.site_status} to={(s) => `/sites?status=${s}`} />
      </Panel>
    );
    case "ports": return <Panel title="Port utilisation"><Stacked rows={data.port_utilisation} to={(s) => `/interfaces?allocation_status=${s}&${siteQ}`} /></Panel>;
    case "vlans": return <Panel title="VLAN utilisation" note={data.scope.site ? "scopes covering this site" : undefined}><Stacked rows={data.vlan_utilisation} to={() => "/vlans"} /></Panel>;
    case "by_type": {
      const rows = data.equipment_by_type.filter((x) => x.count > 0);
      return (
        <Panel title="Equipment by category" note="click a bar">
          {!rows.length ? <Calm text="No equipment registered yet." icon={Server} /> : (
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={rows} margin={{ top: 4, right: 8, left: -18, bottom: 0 }} barCategoryGap="30%" className="cursor-pointer" onClick={onRow<{ code: string }>((r) => nav(`/equipment?type=${r.code}&${siteQ}`))}>
                {GRADS}<CartesianGrid vertical={false} stroke="rgb(var(--line))" strokeOpacity={0.6} />
                <XAxis dataKey="code" tick={{ fill: "rgb(var(--muted))", fontSize: 10 }} axisLine={false} tickLine={false} interval={0} />
                <YAxis allowDecimals={false} tick={{ fill: "rgb(var(--muted))", fontSize: 11 }} axisLine={false} tickLine={false} />
                <Tooltip cursor={{ fill: "rgb(var(--accent) / 0.08)" }} content={<Tip unit="equipment" hint="Click to open the list" />} />
                <Bar dataKey="count" fill="url(#gV)" radius={[4, 4, 0, 0]} maxBarSize={30} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </Panel>
      );
    }
    case "by_site": {
      const rows = data.equipment_by_site;
      const inSite = !!data.scope.site;
      return (
        <Panel title={inSite ? "Equipment by room" : "Equipment by site"} note={inSite ? "rooms / data centers" : "click to focus"}>
          {!rows.length ? <Calm text={inSite ? "No equipment at this site." : "No sites registered yet."} icon={Building2} /> : (
            <ResponsiveContainer width="100%" height={Math.max(120, rows.length * 26)}>
              <BarChart layout="vertical" data={rows} margin={{ top: 0, right: 16, left: 0, bottom: 0 }} barCategoryGap="28%" className="cursor-pointer"
                onClick={onRow<{ id: number; kind: string }>((r) => (r.kind === "site" ? focusSite(r.id) : nav(`/equipment?${siteQ}`)))}>
                {GRADS}<CartesianGrid horizontal={false} stroke="rgb(var(--line))" strokeOpacity={0.6} />
                <XAxis type="number" allowDecimals={false} tick={{ fill: "rgb(var(--muted))", fontSize: 11 }} axisLine={false} tickLine={false} />
                <YAxis type="category" dataKey="code" width={86} tick={{ fill: "rgb(var(--fg))", fontSize: 11 }} axisLine={false} tickLine={false} />
                <Tooltip cursor={{ fill: "rgb(var(--accent) / 0.08)" }} content={<Tip nameKey="name" unit="equipment" hint={inSite ? "Click to open the equipment list" : "Click to focus the dashboard on this site"} />} />
                <Bar dataKey="count" fill="url(#gH)" radius={[0, 4, 4, 0]} maxBarSize={14} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </Panel>
      );
    }
    case "services": {
      const rows = data.client_distribution.map((x) => ({ ...x, name: human(x.service_type) }));
      return (
        <Panel title="Active accesses by service" note="click a bar">
          {!rows.length ? <Calm text="No active client access yet." icon={Boxes} /> : (
            <ResponsiveContainer width="100%" height={200}>
              <BarChart data={rows} margin={{ top: 4, right: 8, left: -18, bottom: 0 }} barCategoryGap="35%" className="cursor-pointer" onClick={onRow<{ service_type: string }>((r) => nav(`/clients?service_type=${r.service_type}`))}>
                {GRADS}<CartesianGrid vertical={false} stroke="rgb(var(--line))" strokeOpacity={0.6} />
                <XAxis dataKey="name" tick={{ fill: "rgb(var(--muted))", fontSize: 11 }} axisLine={false} tickLine={false} />
                <YAxis allowDecimals={false} tick={{ fill: "rgb(var(--muted))", fontSize: 11 }} axisLine={false} tickLine={false} />
                <Tooltip cursor={{ fill: "rgb(var(--accent) / 0.08)" }} content={<Tip unit="accesses" hint="Click to see the clients" />} />
                <Bar dataKey="count" radius={[4, 4, 0, 0]} maxBarSize={40}>
                  {rows.map((r) => <Cell key={r.service_type} fill="url(#gV)" />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          )}
        </Panel>
      );
    }
    case "activity": return (
      <Panel title="Recent activity">
        {!data.recent_activity.length ? <Calm text="No activity recorded yet." /> : (
          <ul className="divide-y divide-line/70">
            {data.recent_activity.map((a) => (
              <li key={a.id} className="flex items-center gap-3 py-2">
                <span className="w-28 shrink-0 font-mono text-[10px] uppercase tracking-wide text-muted">{human(a.action)}</span>
                <span className="min-w-0 flex-1 truncate"><span className="text-muted">{human(a.entity_type)} </span>
                  {ENTITY_LINK[a.entity_type] && a.entity_id && a.action !== "DELETE" ? <Link className="hover:text-accent" to={ENTITY_LINK[a.entity_type] + a.entity_id}>{a.entity_label}</Link> : a.entity_label}</span>
                <span className="shrink-0 text-xs text-muted">{a.username} · {fmtDate(a.created_at)}</span>
              </li>))}
          </ul>
        )}
      </Panel>
    );
  }
}

// ---------------------------------------------------------------- building blocks

/** Chart-level click → the row under the pointer (whole column band is the hit target). */
function onRow<T>(fn: (row: T) => void) {
  return (st: { activePayload?: { payload: T }[] } | null) => { const row = st?.activePayload?.[0]?.payload; if (row) fn(row); };
}

/** Must be a raw <defs> element: Recharts drops custom child components. */
const GRADS = (
    <defs>
      <linearGradient id="gV" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" style={{ stopColor: "rgb(var(--accent2))" }} /><stop offset="100%" style={{ stopColor: "rgb(var(--accent))" }} /></linearGradient>
      <linearGradient id="gH" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" style={{ stopColor: "rgb(var(--accent))" }} /><stop offset="100%" style={{ stopColor: "rgb(var(--accent2))" }} /></linearGradient>
    </defs>
);

function Hero({ data }: { data: Dash }) {
  const { user } = useAuth();
  const t = data.totals;
  const eqTotal = data.equipment_status.reduce((a, r) => a + r.count, 0);
  const ok = data.equipment_status.find((r) => r.status === "OPERATIONAL")?.count ?? 0;
  const down = data.equipment_status.filter((r) => r.status === "DOWN" || r.status === "DEGRADED").reduce((a, r) => a + r.count, 0);
  const portsUsed = (t.reserved_ports ?? 0) + (t.assigned_ports ?? 0);
  const hour = new Date().getHours();
  const greet = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  const siteQ = data.scope.site ? `&site_id=${data.scope.site.id}` : "";
  const stats = [
    { label: "Equipment reported operational", value: eqTotal ? `${Math.round((100 * ok) / eqTotal)}%` : "—", to: `/equipment?status=OPERATIONAL${siteQ}` },
    { label: "Degraded or down", value: down, to: `/equipment?status=DOWN${siteQ}`, warn: down > 0 },
    { label: "Ports in use", value: t.interfaces ? `${Math.round((100 * portsUsed) / t.interfaces)}%` : "—", to: `/interfaces?allocation_status=ASSIGNED${siteQ}` },
    { label: "Awaiting your approval", value: t.pending_approvals_for_me ?? 0, to: "/approvals", warn: (t.pending_approvals_for_me ?? 0) > 0 },
  ];
  return (
    <section className="relative overflow-hidden rounded-2xl border border-line/70 bg-panel/80 p-6 shadow-card">
      <div className="pointer-events-none absolute inset-0 bg-gradient-to-br from-accent/25 via-transparent to-accent2/20" />
      <div className="pointer-events-none absolute -right-24 -top-24 h-72 w-72 rounded-full bg-accent2/25 blur-3xl" />
      <div className="pointer-events-none absolute -bottom-28 left-1/3 h-64 w-64 rounded-full bg-accent/20 blur-3xl" />
      <div className="relative flex flex-wrap items-end justify-between gap-6">
        <div>
          <div className="text-sm font-medium text-muted">{new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}</div>
          <h1 className="mt-1 text-[30px] font-extrabold leading-tight tracking-tight">{greet}, <span className="text-gradient">{user?.full_name.split(" ")[0]}</span></h1>
          <p className="mt-1 max-w-xl text-sm text-muted">{data.scope.site ? `${data.scope.site.name} at a glance.` : "Network operations at a glance."} Statuses are manually reported ({data.status_sources.manual} manual · {data.status_sources.automatic} monitored).</p>
          <div className="mt-4 flex flex-wrap gap-2">
            <Link to="/reservations/new" className="btn-primary"><Plus className="h-4 w-4" />New client access</Link>
            <Link to="/map" className="btn-secondary"><Globe2 className="h-4 w-4" />Map</Link>
            <Link to={data.scope.site ? `/topology?mode=site&id=${data.scope.site.id}` : "/topology"} className="btn-secondary"><Network className="h-4 w-4" />Topology</Link>
            <Link to="/approvals" className="btn-secondary">Approvals<ArrowRight className="h-4 w-4" /></Link>
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {stats.map((x) => (
            <Link key={x.label} to={x.to} className="min-w-[130px] rounded-xl border border-white/10 bg-panel/60 px-4 py-3 backdrop-blur transition-all hover:-translate-y-0.5 hover:border-accent/50">
              <div className={cx("text-[26px] font-extrabold leading-none tabular-nums", x.warn && "text-amber-500")}>{x.value}</div>
              <div className="mt-1.5 text-[11px] leading-tight text-muted">{x.label}</div>
            </Link>
          ))}
        </div>
      </div>
    </section>
  );
}

function Panel({ title, note, action, children }: { title: string; note?: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="card h-full p-5">
      <div className="mb-4 flex items-baseline justify-between gap-2">
        <h2 className="flex items-center gap-2 text-[15px] font-bold"><span className="h-4 w-1 rounded-full bg-brand" />{title}</h2>
        <span className="flex items-center gap-2">{note && <span className="text-xs text-muted">{note}</span>}{action}</span>
      </div>
      {children}
    </section>
  );
}

function Calm({ text, icon: Icon = Info }: { text: string; icon?: typeof Info }) {
  return <div className="flex h-32 flex-col items-center justify-center gap-2 text-center text-sm text-muted"><Icon className="h-6 w-6 opacity-60" />{text}</div>;
}

function Tip({ active, payload, nameKey, unit, hint }: { active?: boolean; payload?: { value: number; payload: Record<string, string> }[]; nameKey?: string; unit: string; hint?: string }) {
  if (!active || !payload?.length) return null;
  const p = payload[0];
  return (
    <div className="card !bg-panel px-3 py-2 text-xs shadow-xl">
      <div className="font-semibold">{nameKey ? p.payload[nameKey] : p.payload.name ?? p.payload.code}</div>
      <div className="text-muted">{p.value} {unit}</div>
      {hint && <div className="mt-1 text-[10px] text-accent">{hint}</div>}
    </div>
  );
}

function StatusBar({ rows, to }: { rows: { status: OpStatus; count: number }[]; to: (s: string) => string }) {
  const nav = useNavigate();
  const total = rows.reduce((s, r) => s + r.count, 0);
  if (!total) return <div className="mt-2 text-sm text-muted">Nothing registered yet.</div>;
  return (<>
    <div className="mt-2 flex h-3 gap-[2px] overflow-hidden rounded-full">{rows.filter((r) => r.count).map((r) => (
      <button key={r.status} title={`${human(r.status)}: ${r.count} — click to list`} onClick={() => nav(to(r.status))}
        className="transition-opacity hover:opacity-75" style={{ flexGrow: r.count, background: STATUS_HEX[r.status] }} />))}</div>
    <div className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1.5">{rows.map((r) => <Link key={r.status} to={to(r.status)} className="flex items-center gap-1.5 hover:opacity-80"><StatusBadge status={r.status} /><span className="text-sm tabular-nums">{r.count}</span></Link>)}</div>
  </>);
}

/** Segmented allocation bar; every segment and legend row opens the matching list. */
function Stacked({ rows, to }: { rows: { status: string; count: number }[]; to: (s: string) => string }) {
  const nav = useNavigate();
  const total = rows.reduce((s, r) => s + r.count, 0);
  if (!total) return <div className="py-6 text-center text-sm text-muted">Nothing documented yet.</div>;
  const used = rows.filter((r) => r.status === "RESERVED" || r.status === "ASSIGNED").reduce((s, r) => s + r.count, 0);
  return (<div>
    <div className="mb-2 flex items-baseline gap-2"><span className="text-gradient text-3xl font-extrabold tabular-nums">{Math.round((100 * used) / total)}%</span><span className="text-xs text-muted">in use · {total} total</span></div>
    <div className="flex h-3 gap-[2px] overflow-hidden rounded-full">{rows.filter((r) => r.count).map((r) => (
      <button key={r.status} title={`${human(r.status)}: ${r.count} — click to list`} onClick={() => nav(to(r.status))}
        className="transition-opacity hover:opacity-75" style={{ flexGrow: r.count, background: stateHex(r.status) }} />))}</div>
    <div className="mt-2.5 grid grid-cols-2 gap-x-4 gap-y-1 text-xs">{rows.map((r) => (
      <Link key={r.status} to={to(r.status)} className="flex items-center gap-1.5 rounded px-1 hover:bg-panel2">
        <span className="h-2 w-2 rounded-sm" style={{ background: stateHex(r.status) }} /><span className="flex-1 text-muted">{human(r.status)}</span><span className="tabular-nums">{r.count}</span></Link>))}</div>
  </div>);
}

