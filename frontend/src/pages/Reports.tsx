import { useState } from "react";
import { Download, FileSpreadsheet } from "lucide-react";
import { download, qs } from "../lib/api";
import { useApi } from "../lib/hooks";
import { RequirePerm, useCrumbs } from "../components/Layout";
import { cx, Empty, ErrorBox, Field, Loading, PageHeader, useToast } from "../components/ui";

interface Result { id: string; title: string; columns: string[]; rows: (string | number)[][]; total: number }

const FILTERS: Record<string, ("site" | "equipment" | "client" | "status" | "dates")[]> = {
  equipment_inventory: ["site", "status"], equipment_by_category: ["site"], port_utilisation: ["site", "equipment"],
  vlan_utilisation: [], ip_utilisation: ["site"], client_accesses: ["site", "equipment", "client", "status", "dates"],
  pri_records: ["client", "status"], vpls_records: ["client", "status"], reservations: ["site", "equipment", "client", "status", "dates"],
  pending_approvals: ["site", "client"], maintenance_history: ["site", "equipment", "status", "dates"], team_activity: ["dates"],
};

export default function ReportsPage() {
  return <RequirePerm perm="reports.view"><ReportsPageInner /></RequirePerm>;
}

function ReportsPageInner() {
  useCrumbs([{ label: "Reports & Analytics" }]);
  const cat = useApi<{ id: string; title: string }[]>("/api/reports");
  const [rid, setRid] = useState("equipment_inventory");
  const [f, setF] = useState<Record<string, string>>({});
  const sites = useApi<{ id: number; code: string }[]>("/api/sites/options");
  const eqs = useApi<{ items: { id: number; name: string }[] }>("/api/equipment?per_page=200");
  const clients = useApi<{ items: { id: number; name: string }[] }>("/api/clients?per_page=200");
  const params = qs({ site_id: f.site_id, equipment_id: f.equipment_id, client_id: f.client_id, status: f.status, date_from: f.date_from, date_to: f.date_to });
  const res = useApi<Result>(`/api/reports/${rid}${params}`);
  const toast = useToast();
  const avail = FILTERS[rid] ?? [];
  const exp = (fmt: string) => download(`/api/reports/${rid}${params}${params ? "&" : "?"}format=${fmt}`, `${rid}.${fmt}`).catch(() => toast("err", "Export failed."));
  return (
    <RequirePerm perm="reports.view">
      <PageHeader title="Reports & Analytics" subtitle="Live reports from the database, exportable to CSV and Excel." />
      <div className="grid gap-4 lg:grid-cols-[240px_1fr]">
        <nav className="card h-fit p-2">{cat.data?.map((r) => (
          <button key={r.id} onClick={() => { setRid(r.id); setF({}); }} className={cx("block w-full rounded px-3 py-2 text-left text-sm", rid === r.id ? "bg-accent/15 text-accent" : "hover:bg-panel2")}>{r.title}</button>))}</nav>
        <div>
          <div className="card mb-3 flex flex-wrap items-end gap-3 p-3">
            {avail.includes("site") && <Field label="Site"><select className="input py-1.5" value={f.site_id ?? ""} onChange={(e) => setF({ ...f, site_id: e.target.value })}><option value="">All</option>{sites.data?.map((s) => <option key={s.id} value={s.id}>{s.code}</option>)}</select></Field>}
            {avail.includes("equipment") && <Field label="Equipment"><select className="input py-1.5" value={f.equipment_id ?? ""} onChange={(e) => setF({ ...f, equipment_id: e.target.value })}><option value="">All</option>{eqs.data?.items.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>}
            {avail.includes("client") && <Field label="Client"><select className="input py-1.5" value={f.client_id ?? ""} onChange={(e) => setF({ ...f, client_id: e.target.value })}><option value="">All</option>{clients.data?.items.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>}
            {avail.includes("status") && <Field label="Status"><input className="input py-1.5 uppercase" placeholder="e.g. ACTIVE" value={f.status ?? ""} onChange={(e) => setF({ ...f, status: e.target.value.toUpperCase() })} /></Field>}
            {avail.includes("dates") && <>
              <Field label="From"><input type="date" className="input py-1.5" value={f.date_from ?? ""} onChange={(e) => setF({ ...f, date_from: e.target.value })} /></Field>
              <Field label="To"><input type="date" className="input py-1.5" value={f.date_to ?? ""} onChange={(e) => setF({ ...f, date_to: e.target.value })} /></Field></>}
            <div className="ml-auto flex gap-2">
              <button className="btn-secondary" onClick={() => exp("csv")}><Download className="h-4 w-4" />CSV</button>
              <button className="btn-secondary" onClick={() => exp("xlsx")}><FileSpreadsheet className="h-4 w-4" />Excel</button></div>
          </div>
          <div className="card overflow-x-auto">
            {res.error ? <div className="p-4"><ErrorBox error={res.error} /></div> : !res.data || res.loading ? <Loading /> : !res.data.rows.length ? <Empty title="No data for these filters" /> : (<>
              <table className="w-full text-sm"><thead className="border-b border-line"><tr>{res.data.columns.map((c) => <th key={c} className="th whitespace-nowrap">{c}</th>)}</tr></thead>
                <tbody className="divide-y divide-line/70">{res.data.rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j} className={cx("td whitespace-nowrap", typeof c === "number" && "text-right tabular-nums")}>{c === "" ? <span className="text-muted">—</span> : String(c)}</td>)}</tr>)}</tbody></table>
              <div className="border-t border-line px-3 py-2 text-xs text-muted">{res.data.total} row(s){res.data.total > res.data.rows.length && ` — first ${res.data.rows.length} shown; exports contain all rows`}</div></>)}
          </div>
        </div>
      </div>
    </RequirePerm>
  );
}
