import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { CircleMarker, MapContainer, Polyline, TileLayer, Tooltip, useMapEvents } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import { Crosshair, MapPinOff, X } from "lucide-react";
import { api, ApiError } from "../lib/api";
import { useApi } from "../lib/hooks";
import { useAuth } from "../lib/auth";
import { OP_STATUSES, SITE_CATEGORIES, type Site } from "../lib/types";
import { useCrumbs } from "../components/Layout";
import { Confirm, cx, ErrorBox, human, KV, Loading, STATUS_HEX, StatusBadge, useToast } from "../components/ui";

type MapSite = Site & { equipment_by_type: Record<string, number>; equipment_count: number; worst_equipment_status: string | null };
interface MapData { sites: MapSite[]; links: { id: number; a: number; b: number; link_type: string; description: string | null }[]; missing_coordinates: number }

const CATEGORY_RADIUS: Record<string, number> = { CORE: 13, DATA_CENTER: 12, POP: 10, CENTRAL_OFFICE: 10, AGGREGATION: 9, ACCESS: 7, RADIO_SITE: 7, CUSTOMER: 6, OFFICE: 6, OTHER: 6 };
const LINK_DASH: Record<string, string | undefined> = { MICROWAVE: "6 6", SATELLITE: "2 6", LOGICAL: "1 5", LEASED_LINE: "10 4" };

function ClickCatcher({ onClick }: { onClick: (lat: number, lng: number) => void }) {
  useMapEvents({ click: (e) => onClick(e.latlng.lat, e.latlng.lng) });
  return null;
}

export default function MapPage() {
  useCrumbs([{ label: "Infrastructure Map" }]);
  const { can } = useAuth();
  const admin = can("infra.manage");
  const { data, error, reload } = useApi<MapData>("/api/map");
  const [cat, setCat] = useState("");
  const [st, setSt] = useState("");
  const [q, setQ] = useState("");
  const [sel, setSel] = useState<MapSite | null>(null);
  const [placing, setPlacing] = useState<MapSite | null>(null);
  const [pending, setPending] = useState<{ lat: number; lng: number } | null>(null);
  const toast = useToast();

  const visible = useMemo(() => (data?.sites ?? []).filter((s) => s.latitude !== null && (!cat || s.category === cat) && (!st || s.status === st)
    && (!q || `${s.code} ${s.name} ${s.city ?? ""}`.toLowerCase().includes(q.toLowerCase()))), [data, cat, st, q]);
  const byId = useMemo(() => new Map((data?.sites ?? []).map((s) => [s.id, s])), [data]);
  const center = useMemo<[number, number]>(() => {
    const pts = (data?.sites ?? []).filter((s) => s.latitude !== null);
    if (!pts.length) return [20, 0];
    return [pts.reduce((a, s) => a + s.latitude!, 0) / pts.length, pts.reduce((a, s) => a + s.longitude!, 0) / pts.length];
  }, [data]);

  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const unplaced = data.sites.filter((s) => s.latitude === null);

  const savePlacement = async () => {
    if (!placing || !pending) return;
    try {
      await api.put(`/api/sites/${placing.id}`, { latitude: +pending.lat.toFixed(6), longitude: +pending.lng.toFixed(6), row_version: placing.row_version });
      toast("ok", `${placing.code} placed on the map.`); setPlacing(null); setPending(null); reload();
    } catch (e) { toast("err", (e as ApiError).message); setPending(null); }
  };

  return (
    <div className="-mx-6 -my-6 flex h-[calc(100vh-56px)]">
      <aside className="w-72 shrink-0 overflow-y-auto border-r border-line bg-panel p-4">
        <h1 className="mb-3 font-semibold">Infrastructure Map</h1>
        <input className="input mb-2" placeholder="Search sites…" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="input mb-2" value={cat} onChange={(e) => setCat(e.target.value)}><option value="">All categories</option>{SITE_CATEGORIES.map((c) => <option key={c} value={c}>{human(c)}</option>)}</select>
        <select className="input mb-4" value={st} onChange={(e) => setSt(e.target.value)}><option value="">All statuses</option>{OP_STATUSES.map((s) => <option key={s} value={s}>{human(s)}</option>)}</select>
        <div className="mb-4 space-y-1 text-xs text-muted">
          <div className="font-medium text-fg">Legend</div>
          {OP_STATUSES.map((s) => <div key={s} className="flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-full" style={{ background: STATUS_HEX[s] }} />{human(s)} (site status, manual)</div>)}
          <div>Marker size = site category · dashed = microwave / logical links</div>
        </div>
        <div className="mb-1 text-xs font-medium">{visible.length} site(s) shown</div>
        <ul className="mb-4 max-h-60 overflow-y-auto text-sm">{visible.map((s) => <li key={s.id}><button className={cx("w-full truncate rounded px-2 py-1 text-left hover:bg-panel2", sel?.id === s.id && "bg-accent/10 text-accent")} onClick={() => setSel(s)}>{s.code} <span className="text-muted">{s.name}</span></button></li>)}</ul>
        {unplaced.length > 0 && (
          <div className="rounded-md border border-amber-500/30 bg-amber-500/5 p-3 text-xs">
            <div className="mb-1 flex items-center gap-1.5 font-medium text-amber-500"><MapPinOff className="h-3.5 w-3.5" />{unplaced.length} site(s) without coordinates</div>
            <div className="text-muted">Not shown on the map — coordinates are never guessed.</div>
            {admin && <select className="input mt-2 text-xs" value={placing?.id ?? ""} onChange={(e) => setPlacing(unplaced.find((s) => s.id === +e.target.value) ?? null)}>
              <option value="">Place a site by clicking the map…</option>{unplaced.map((s) => <option key={s.id} value={s.id}>{s.code} — {s.name}</option>)}</select>}
          </div>
        )}
      </aside>
      <div className="relative flex-1">
        {placing && <div className="absolute left-1/2 top-3 z-[500] flex -translate-x-1/2 items-center gap-2 rounded-md bg-accent px-3 py-1.5 text-sm text-white shadow-lg">
          <Crosshair className="h-4 w-4" />Click the location of {placing.code}<button onClick={() => setPlacing(null)}><X className="h-4 w-4" /></button></div>}
        <MapContainer center={center} zoom={visible.length ? 7 : 2} className={cx("h-full w-full", placing && "cursor-crosshair")} style={{ background: "#0b1220" }}>
          <TileLayer attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
          {placing && <ClickCatcher onClick={(lat, lng) => setPending({ lat, lng })} />}
          {data.links.map((l) => {
            const a = byId.get(l.a), b = byId.get(l.b);
            if (!a?.latitude || !b?.latitude || !visible.includes(a) || !visible.includes(b)) return null;
            return <Polyline key={l.id} positions={[[a.latitude, a.longitude!], [b.latitude, b.longitude!]]} pathOptions={{ color: "#60a5fa", weight: 2, opacity: 0.7, dashArray: LINK_DASH[l.link_type] }}>
              <Tooltip sticky>{a.code} ↔ {b.code} · {human(l.link_type)}</Tooltip></Polyline>;
          })}
          {visible.map((s) => (
            <CircleMarker key={s.id} center={[s.latitude!, s.longitude!]} radius={CATEGORY_RADIUS[s.category] ?? 7}
              eventHandlers={{ click: () => setSel(s) }}
              pathOptions={{ color: sel?.id === s.id ? "#fff" : "#0b1220", weight: sel?.id === s.id ? 3 : 1.5, fillColor: STATUS_HEX[s.status], fillOpacity: 0.9 }}>
              <Tooltip direction="top" offset={[0, -6]}>{s.code} · {s.equipment_count} equipment</Tooltip>
            </CircleMarker>
          ))}
        </MapContainer>
        {sel && (
          <div className="card absolute right-4 top-4 z-[500] w-80 p-4 shadow-2xl">
            <div className="mb-2 flex items-start justify-between"><div><div className="font-semibold">{sel.name}</div><div className="mono text-xs text-muted">{sel.code} · {human(sel.category)}</div></div>
              <button className="btn-ghost p-1" onClick={() => setSel(null)}><X className="h-4 w-4" /></button></div>
            <dl className="text-sm"><KV label="Status" value={<StatusBadge status={sel.status} source={sel.status_source} />} /><KV label="City" value={sel.city} />
              <KV label="Coordinates" value={`${sel.latitude}, ${sel.longitude}`} mono />
              <KV label="Equipment" value={sel.equipment_count ? Object.entries(sel.equipment_by_type).map(([k, v]) => `${v} ${k}`).join(", ") : "none"} />
              {sel.worst_equipment_status && sel.worst_equipment_status !== "OPERATIONAL" && <KV label="Worst device" value={<StatusBadge status={sel.worst_equipment_status as Site["status"]} />} />}
              <KV label="Connected sites" value={data.links.filter((l) => l.a === sel.id || l.b === sel.id).map((l) => byId.get(l.a === sel.id ? l.b : l.a)?.code).join(", ")} /></dl>
            <div className="mt-3 flex gap-2"><Link className="btn-primary flex-1 text-xs" to={`/equipment?site_id=${sel.id}`}>Equipment</Link>
              <Link className="btn-secondary flex-1 text-xs" to={`/sites/${sel.id}`}>Site details</Link><Link className="btn-secondary text-xs" to={`/topology?mode=site&id=${sel.id}`}>Topology</Link></div>
          </div>
        )}
      </div>
      <Confirm open={!!pending} onClose={() => setPending(null)} onConfirm={savePlacement} danger={false} confirmLabel="Save location"
        title={`Place ${placing?.code}?`} message={pending ? `Set coordinates to ${pending.lat.toFixed(6)}, ${pending.lng.toFixed(6)}.` : ""} />
    </div>
  );
}
