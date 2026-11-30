import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import {
  Activity, Boxes, Building2, CalendarClock, Check, CheckSquare, ChevronRight, ChevronsLeft, ChevronsRight, Database,
  FileBarChart, Globe2, KeyRound, LayoutDashboard, LogOut, Monitor, Moon, Network, Palette, Search, Server, Settings,
  Share2, Sparkles, Factory, Bot, Sun, Tags, Users, Wrench, Cable, Bell, Boxes as BoxIcon, Hash, User as UserIcon,
} from "lucide-react";
import { useAuth } from "../lib/auth";
import { api } from "../lib/api";
import { useDebounced } from "../lib/hooks";
import { THEMES, useThemeSettings, type Mode } from "../lib/theme";
import { cx, StatusBadge } from "./ui";
import type { OpStatus } from "../lib/types";
import { ChangePasswordModal } from "../pages/Login";

type NavItem = { to: string; label: string; icon: typeof Activity; perm?: string };
const GROUPS: { title: string; items: NavItem[] }[] = [
  { title: "Overview", items: [
    { to: "/", label: "NOC Dashboard", icon: LayoutDashboard },
    { to: "/map", label: "Infrastructure Map", icon: Globe2 },
    { to: "/topology", label: "Network Topology", icon: Share2 },
  ] },
  { title: "Infrastructure", items: [
    { to: "/sites", label: "Sites & Locations", icon: Building2 },
    { to: "/equipment", label: "Equipment Inventory", icon: Server },
    { to: "/interfaces", label: "Interfaces & Ports", icon: Cable },
    { to: "/vendors", label: "Vendors", icon: Factory },
  ] },
  { title: "Network resources", items: [
    { to: "/ipam", label: "IP Address Management", icon: Network },
    { to: "/vlans", label: "VLAN Management", icon: Tags },
  ] },
  { title: "Client operations", items: [
    { to: "/clients", label: "Clients & Services", icon: Boxes },
    { to: "/reservations", label: "Resource Reservations", icon: CalendarClock },
    { to: "/approvals", label: "Approval Center", icon: CheckSquare },
  ] },
  { title: "Operations", items: [
    { to: "/incidents", label: "Incidents & Maintenance", icon: Wrench },
    { to: "/reports", label: "Reports & Analytics", icon: FileBarChart, perm: "reports.view" },
    { to: "/legacy", label: "Legacy Data Transition", icon: Database, perm: "imports.manage" },
  ] },
  { title: "Administration", items: [
    { to: "/users", label: "User Management", icon: Users, perm: "users.manage" },
    { to: "/settings", label: "Settings", icon: Settings, perm: "settings.manage" },
  ] },
];

// ---------------------------------------------------------------- breadcrumbs

type Crumb = { label: string; to?: string };
const CrumbCtx = createContext<(c: Crumb[]) => void>(() => {});
export function useCrumbs(crumbs: Crumb[]) {
  const set = useContext(CrumbCtx);
  const key = JSON.stringify(crumbs);
  useEffect(() => { set(crumbs); }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
}

const ROLE_LABEL = { ADMIN: "Administrator", MANAGER: "Manager", USER: "User" } as const;

export function BrandMark({ className }: { className?: string }) {
  return (
    <div className={cx("relative flex items-center justify-center rounded-xl bg-brand shadow-glow", className ?? "h-9 w-9")}>
      <svg viewBox="0 0 32 32" className="h-[62%] w-[62%]" fill="none" stroke="white" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="16" cy="7" r="3" fill="white" stroke="none" /><circle cx="7" cy="24" r="3" fill="white" stroke="none" /><circle cx="25" cy="24" r="3" fill="white" stroke="none" />
        <path d="M16 10 L8.5 21.5 M16 10 L23.5 21.5 M10 24 H22" opacity="0.85" />
      </svg>
    </div>
  );
}

export default function Layout() {
  const { user, logout, can } = useAuth();
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem("noc-ste.sidebar") === "1"; } catch { return false; }
  });
  const [crumbs, setCrumbs] = useState<Crumb[]>([]);
  const [menu, setMenu] = useState(false);
  const [pwOpen, setPwOpen] = useState(false);
  const [pendingCount, setPendingCount] = useState(0);
  useEffect(() => {
    const load = () => api.get<{ total: number }>("/api/approvals").then((r) => setPendingCount(r.total)).catch(() => {});
    load();
    const t = setInterval(load, 60000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    try { localStorage.setItem("noc-ste.sidebar", collapsed ? "1" : "0"); } catch { /* ignore */ }
  }, [collapsed]);

  const initials = user?.full_name.split(" ").map((p) => p[0]).slice(0, 2).join("").toUpperCase();

  return (
    <CrumbCtx.Provider value={setCrumbs}>
      <div className="flex h-full">
        <aside className={cx("relative flex shrink-0 flex-col border-r border-line/70 bg-panel/70 backdrop-blur-xl transition-[width] duration-200",
          collapsed ? "w-[68px]" : "w-[256px]")}>
          <div className="flex h-16 items-center gap-3 px-4">
            <BrandMark className="h-9 w-9 shrink-0" />
            {!collapsed && (
              <div className="leading-tight">
                <div className="text-[15px] font-extrabold tracking-tight">NOC<span className="text-gradient">-STE</span></div>
                <div className="text-[11px] font-medium text-muted">Telecom & IT Asset Manager</div>
              </div>
            )}
          </div>
          <nav className="flex-1 overflow-y-auto px-3 pb-3">
            {GROUPS.map((g) => {
              const items = g.items.filter((n) => !n.perm || can(n.perm));
              if (!items.length) return null;
              return (
                <div key={g.title} className="mt-3">
                  {!collapsed ? <div className="mb-1 px-2.5 text-[10px] font-bold uppercase tracking-[0.12em] text-muted/80">{g.title}</div>
                    : <div className="mx-auto mb-1 h-px w-6 bg-line" />}
                  {items.map((n) => {
                    const Icon = n.icon;
                    const badge = n.to === "/approvals" ? pendingCount : 0;
                    return (
                      <NavLink key={n.to} to={n.to} end={n.to === "/"} title={collapsed ? n.label : undefined}
                        className={({ isActive }) => cx("group relative mb-0.5 flex items-center gap-3 rounded-lg px-2.5 py-2 text-[13px] transition-all",
                          isActive ? "bg-gradient-to-r from-accent/20 to-accent2/10 font-semibold text-fg"
                            : "text-fg/75 hover:bg-panel2 hover:text-fg")}>
                        {({ isActive }) => (<>
                          {isActive && <span className="absolute -left-3 top-1.5 bottom-1.5 w-1 rounded-r-full bg-brand" />}
                          <span className={cx("flex h-7 w-7 shrink-0 items-center justify-center rounded-md transition-colors",
                            isActive ? "bg-brand text-white shadow-glow" : "bg-panel2 text-muted group-hover:text-accent")}>
                            <Icon className="h-[15px] w-[15px]" />
                          </span>
                          {!collapsed && <span className="flex-1 truncate">{n.label}</span>}
                          {badge > 0 && <span className={cx("rounded-full bg-gradient-to-r from-amber-400 to-orange-500 px-1.5 text-[10px] font-bold text-black",
                            collapsed && "absolute right-1 top-0.5")}>{badge}</span>}
                        </>)}
                      </NavLink>
                    );
                  })}
                </div>
              );
            })}
          </nav>
          <button className="flex items-center gap-2 border-t border-line/70 px-5 py-3 text-xs text-muted hover:text-fg"
            onClick={() => setCollapsed((c) => !c)}>
            {collapsed ? <ChevronsRight className="h-4 w-4" /> : <><ChevronsLeft className="h-4 w-4" /> Collapse</>}
          </button>
        </aside>

        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-30 flex h-16 shrink-0 items-center gap-4 border-b border-line/70 bg-panel/60 px-6 backdrop-blur-xl">
            <nav className="flex min-w-0 items-center gap-1 text-sm text-muted">
              {crumbs.map((c, i) => (
                <span key={i} className="flex items-center gap-1 truncate">
                  {i > 0 && <ChevronRight className="h-3.5 w-3.5 opacity-60" />}
                  {c.to ? <Link to={c.to} className="hover:text-fg">{c.label}</Link> : <span className="font-semibold text-fg">{c.label}</span>}
                </span>
              ))}
            </nav>
            <div className="ml-auto flex items-center gap-1.5">
              <GlobalSearch />
              <ThemePicker />
              <NotificationBell />
              <div className="relative ml-1">
                <button className="flex items-center gap-2 rounded-full p-0.5 pr-1 ring-1 ring-line/0 hover:ring-line" onClick={() => setMenu((m) => !m)} title={user?.full_name}>
                  <div className="flex h-8 w-8 items-center justify-center rounded-full bg-brand text-[11px] font-bold text-white">{initials}</div>
                </button>
                {menu && (
                  <div className="card !bg-panel absolute right-0 top-11 z-40 w-56 py-1.5 shadow-2xl" onMouseLeave={() => setMenu(false)}>
                    <div className="border-b border-line/70 px-3 pb-2 pt-1"><div className="text-sm font-semibold">{user?.full_name}</div><div className="text-xs text-muted">{user && ROLE_LABEL[user.role]} · {user?.username}</div></div>
                    <Link to="/account/api" onClick={() => setMenu(false)} className="mt-1 flex w-full items-center gap-2 px-3 py-2 text-left hover:bg-panel2">
                      <Bot className="h-4 w-4" /> API & MCP access
                    </Link>
                    <button className="flex w-full items-center gap-2 px-3 py-2 text-left hover:bg-panel2"
                      onClick={() => { setMenu(false); setPwOpen(true); }}>
                      <KeyRound className="h-4 w-4" /> Change password
                    </button>
                    <button className="flex w-full items-center gap-2 px-3 py-2 text-left text-red-400 hover:bg-panel2" onClick={logout}>
                      <LogOut className="h-4 w-4" /> Sign out
                    </button>
                  </div>
                )}
              </div>
            </div>
          </header>
          <main className="flex-1 overflow-y-auto">
            <div className="mx-auto max-w-[1480px] px-6 py-6"><Outlet /></div>
          </main>
        </div>
      </div>
      <ChangePasswordModal open={pwOpen} onClose={() => setPwOpen(false)} />
    </CrumbCtx.Provider>
  );
}

// ---------------------------------------------------------------- appearance

const MODES: { id: Mode; label: string; icon: typeof Sun }[] = [
  { id: "dark", label: "Dark", icon: Moon }, { id: "light", label: "Light", icon: Sun }, { id: "system", label: "System", icon: Monitor },
];

export function ThemePicker() {
  const { theme, mode, ambient, setTheme, setMode, setAmbient } = useThemeSettings();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const h = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, [open]);
  return (
    <div className="relative" ref={ref}>
      <button className="btn-ghost p-2" onClick={() => setOpen((o) => !o)} title="Appearance"><Palette className="h-[18px] w-[18px]" /></button>
      {open && (
        <div className="card !bg-panel absolute right-0 top-11 z-40 w-[340px] p-4 shadow-2xl">
          <div className="mb-3 flex items-center justify-between"><span className="font-bold">Appearance</span><span className="text-[11px] text-muted">Saved on this browser</span></div>
          <div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-muted">Colour theme</div>
          <div className="mb-4 grid grid-cols-1 gap-1.5">
            {THEMES.map((t) => (
              <button key={t.id} onClick={() => setTheme(t.id)}
                className={cx("flex items-center gap-3 rounded-lg border px-2.5 py-2 text-left transition-all",
                  theme === t.id ? "border-accent bg-accent/10" : "border-line/70 hover:border-accent/40")}>
                <span className="h-8 w-8 shrink-0 rounded-lg shadow-md" style={{ background: `linear-gradient(135deg, ${t.from}, ${t.to})` }} />
                <span className="flex-1"><span className="block text-sm font-semibold">{t.name}</span><span className="block text-[11px] text-muted">{t.hint}</span></span>
                {theme === t.id && <Check className="h-4 w-4 text-accent" />}
              </button>
            ))}
          </div>
          <div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-muted">Mode</div>
          <div className="mb-4 grid grid-cols-3 gap-1 rounded-lg bg-panel2 p-1">
            {MODES.map((m) => (
              <button key={m.id} onClick={() => setMode(m.id)} className={cx("flex items-center justify-center gap-1.5 rounded-md py-1.5 text-xs font-semibold transition-all",
                mode === m.id ? "bg-brand text-white shadow-glow" : "text-muted hover:text-fg")}><m.icon className="h-3.5 w-3.5" />{m.label}</button>
            ))}
          </div>
          <div className="flex items-center justify-between rounded-lg border border-line/70 px-3 py-2.5">
            <span className="flex items-center gap-2.5"><Sparkles className="h-4 w-4 shrink-0 text-accent" /><span><span className="block text-sm font-semibold">Ambient glow</span><span className="block text-[11px] text-muted">Soft colour behind pages</span></span></span>
            <button onClick={() => setAmbient(!ambient)} className={cx("relative h-5 w-9 rounded-full transition-colors", ambient ? "bg-brand" : "bg-line")}>
              <span className={cx("absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all", ambient ? "left-[18px]" : "left-0.5")} />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- global search

interface SearchResult {
  interfaces: { id: number; name: string; equipment_id: number; equipment: string; allocation_status: string }[];
  vlans: { id: number; vlan_id: number; name: string | null; scope: string; scope_id: number; status: string }[];
  clients: { id: number; name: string; reference: string }[];
  services: { id: number; reference: string; service_type: string; client_id: number; client: string }[];
  sites: { id: number; name: string; code: string; city: string | null; status: OpStatus }[];
  equipment: { id: number; name: string; type: string; site: string; status: OpStatus; match_field: string; match_value: string }[];
}

function GlobalSearch() {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [res, setRes] = useState<SearchResult | null>(null);
  const dq = useDebounced(q, 200);
  const ref = useRef<HTMLInputElement>(null);
  const nav = useNavigate();

  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); ref.current?.focus(); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);

  useEffect(() => {
    if (!dq.trim() || (dq.trim().length < 2 && !/^\d+$/.test(dq.trim()))) { setRes(null); return; }
    let live = true;
    api.get<SearchResult>(`/api/search?q=${encodeURIComponent(dq.trim())}`).then((r) => live && setRes(r)).catch(() => {});
    return () => { live = false; };
  }, [dq]);

  const go = (to: string) => { setOpen(false); setQ(""); nav(to); };
  const empty = res && !res.sites.length && !res.equipment.length && !res.interfaces.length && !res.vlans.length && !res.clients.length && !res.services.length;
  const Head = ({ t }: { t: string }) => <div className="px-3 pb-1 pt-2 text-[10px] font-semibold uppercase tracking-wider text-muted">{t}</div>;
  const Row = ({ to, icon: I, main, sub, right }: { to: string; icon: typeof Activity; main: ReactNode; sub?: ReactNode; right?: ReactNode }) => (
    <button onMouseDown={() => go(to)} className="flex w-full items-center gap-3 px-3 py-2 text-left hover:bg-panel2">
      <I className="h-4 w-4 shrink-0 text-muted" /><span className="min-w-0 flex-1"><span className="block truncate">{main}</span>{sub && <span className="block truncate text-xs text-muted">{sub}</span>}</span>{right}</button>
  );

  return (
    <div className="relative">
      <div className="flex w-72 items-center gap-2 rounded-full border border-line/80 bg-panel2/70 px-3.5 transition-all focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/25 lg:w-[26rem]">
        <Search className="h-4 w-4 text-muted" />
        <input ref={ref} value={q} onChange={(e) => { setQ(e.target.value); setOpen(true); }}
          onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)}
          placeholder="Search sites, devices, IPs, VLANs, clients, ND refs…" className="w-full bg-transparent py-2 text-sm outline-none placeholder:text-muted/70" />
        <span className="kbd hidden whitespace-nowrap lg:inline">Ctrl K</span>
      </div>
      {open && res && (
        <div className="card !bg-panel absolute right-0 top-10 z-40 max-h-[70vh] w-[28rem] overflow-y-auto py-1 shadow-2xl">
          {empty && <div className="px-4 py-6 text-center text-sm text-muted">No matches for “{dq}”.</div>}
          {res.sites.length > 0 && <div className="px-3 pb-1 pt-2 text-[10px] font-semibold uppercase tracking-wider text-muted">Sites</div>}
          {res.sites.map((s) => (
            <button key={`s${s.id}`} onMouseDown={() => go(`/sites/${s.id}`)}
              className="flex w-full items-center gap-3 px-3 py-2 text-left hover:bg-panel2">
              <Building2 className="h-4 w-4 text-muted" />
              <span className="flex-1 truncate">{s.name} <span className="mono text-muted">{s.code}</span></span>
              <StatusBadge status={s.status} />
            </button>
          ))}
          {res.equipment.length > 0 && <div className="px-3 pb-1 pt-2 text-[10px] font-semibold uppercase tracking-wider text-muted">Equipment</div>}
          {res.equipment.map((e) => (
            <button key={`e${e.id}`} onMouseDown={() => go(`/equipment/${e.id}`)}
              className="flex w-full items-center gap-3 px-3 py-2 text-left hover:bg-panel2">
              <Server className="h-4 w-4 text-muted" />
              <span className="min-w-0 flex-1">
                <span className="block truncate">{e.name}</span>
                <span className="block truncate text-xs text-muted">
                  {e.type} · {e.site}{e.match_field !== "name" && <> · <span className="mono">{e.match_value}</span></>}
                </span>
              </span>
              <StatusBadge status={e.status} />
            </button>
          ))}
          {res.clients.length > 0 && <Head t="Clients" />}
          {res.clients.map((c) => <Row key={`c${c.id}`} to={`/clients/${c.id}`} icon={UserIcon} main={c.name} sub={c.reference} />)}
          {res.services.length > 0 && <Head t="Services / ND references" />}
          {res.services.map((x) => <Row key={`v${x.id}`} to={`/clients/${x.client_id}`} icon={BoxIcon} main={<span className="mono">{x.reference}</span>} sub={`${x.service_type} · ${x.client}`} />)}
          {res.interfaces.length > 0 && <Head t="Interfaces" />}
          {res.interfaces.map((i) => <Row key={`i${i.id}`} to={`/equipment/${i.equipment_id}?tab=interfaces`} icon={Cable} main={<span className="mono">{i.name}</span>} sub={i.equipment} right={<span className="text-[10px] text-muted">{i.allocation_status}</span>} />)}
          {res.vlans.length > 0 && <Head t="VLANs" />}
          {res.vlans.map((v) => <Row key={`l${v.id}`} to={`/vlans/${v.scope_id}`} icon={Hash} main={<span className="mono">VLAN {v.vlan_id}{v.name && ` · ${v.name}`}</span>} sub={v.scope} right={<span className="text-[10px] text-muted">{v.status}</span>} />)}
        </div>
      )}
    </div>
  );
}

export function RequirePerm({ perm, children }: { perm: string; children: ReactNode }) {
  const { can } = useAuth();
  if (!can(perm)) return <div className="py-20 text-center text-muted">You do not have access to this section.</div>;
  return <>{children}</>;
}

// ---------------------------------------------------------------- notifications

interface Note { id: number; created_at: string; kind: string; title: string; body: string | null; link: string | null; read: boolean }

function NotificationBell() {
  const [data, setData] = useState<{ items: Note[]; unread: number }>({ items: [], unread: 0 });
  const [open, setOpen] = useState(false);
  const nav = useNavigate();
  const load = () => api.get<{ items: Note[]; unread: number }>("/api/notifications").then(setData).catch(() => {});
  useEffect(() => { load(); const t = setInterval(load, 45000); return () => clearInterval(t); }, []);
  const openNote = async (n: Note) => {
    setOpen(false);
    if (!n.read) await api.post(`/api/notifications/${n.id}/read`).catch(() => {});
    load();
    if (n.link) nav(n.link);
  };
  return (
    <div className="relative">
      <button className="btn-ghost relative p-2" onClick={() => { setOpen((o) => !o); load(); }} title="Notifications">
        <Bell className="h-[18px] w-[18px]" />
        {data.unread > 0 && <span className="absolute right-1 top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-gradient-to-r from-rose-500 to-red-500 px-1 text-[9px] ring-2 ring-panel font-bold text-white">{data.unread}</span>}
      </button>
      {open && (
        <div className="card !bg-panel absolute right-0 top-10 z-40 w-96 shadow-2xl" onMouseLeave={() => setOpen(false)}>
          <div className="flex items-center justify-between border-b border-line px-4 py-2.5"><span className="font-semibold">Notifications</span>
            {data.unread > 0 && <button className="text-xs text-accent" onClick={async () => { await api.post("/api/notifications/read-all"); load(); }}>Mark all read</button>}</div>
          <ul className="max-h-[60vh] overflow-y-auto">
            {!data.items.length && <li className="px-4 py-8 text-center text-sm text-muted">Nothing yet.</li>}
            {data.items.map((n) => (
              <li key={n.id}><button onClick={() => openNote(n)} className={cx("block w-full border-b border-line/60 px-4 py-2.5 text-left hover:bg-panel2", !n.read && "bg-accent/5")}>
                <div className="flex items-start gap-2">{!n.read && <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-accent" />}
                  <div className="min-w-0"><div className="text-sm font-medium">{n.title}</div>{n.body && <div className="truncate text-xs text-muted">{n.body}</div>}
                    <div className="text-[11px] text-muted">{new Date(n.created_at).toLocaleString()}</div></div></div>
              </button></li>))}
          </ul>
        </div>
      )}
    </div>
  );
}
