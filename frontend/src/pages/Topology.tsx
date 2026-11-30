import { memo, useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  Background, Controls, Handle, MiniMap, Position, ReactFlow, ReactFlowProvider, useEdgesState, useNodesState,
  type Connection as FlowConnection, type Edge, type Node, type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { RotateCcw, Save, X } from "lucide-react";
import { api, ApiError, qs } from "../lib/api";
import { useApi } from "../lib/hooks";
import { useAuth } from "../lib/auth";
import { useThemeSettings } from "../lib/theme";
import { LINK_TECHNOLOGIES, type EquipmentType, type Iface, type OpStatus } from "../lib/types";
import { useCrumbs } from "../components/Layout";
import { cx, ErrorBox, human, KV, Loading, STATUS_HEX, StatusBadge, useToast } from "../components/ui";
import { FormModal } from "../components/FormModal";

interface TNode {
  id: string; equipment_id?: number; name: string; hostname?: string | null; type: string; type_name?: string; color?: string | null;
  status?: OpStatus; status_source?: string; site: { id: number; code: string }; management_ip?: string | null; external?: boolean;
  highlight?: boolean; client?: boolean; rank?: number; service?: { type: string; reference: string } | null; position: { x: number; y: number };
}
interface TEdge { id: string; source: string; target: string; source_interface: string | null; target_interface: string | null; kind: string; technology: string; bandwidth_mbps?: number | null; status: OpStatus | null; highlight?: boolean; connection_id?: number }
interface Topo { view_key: string; has_saved_layout: boolean; nodes: TNode[]; edges: TEdge[] }

const EquipmentNode = memo(({ data, selected }: NodeProps<Node<TNode & Record<string, unknown>>>) => {
  const d = data as unknown as TNode;
  if (d.client) {
    return (
      <div className="rounded-full border-2 border-accent bg-accent/15 px-4 py-2 text-center shadow-lg">
        <Handle type="target" position={Position.Top} className="!bg-accent" />
        <div className="text-[11px] font-semibold">{d.name}</div>
        <div className="text-[9px] uppercase text-muted">client{d.service ? ` · ${d.service.type} ${d.service.reference}` : ""}</div>
      </div>
    );
  }
  return (
    <div className={cx("w-[170px] rounded-lg border bg-panel px-3 py-2 shadow-lg transition-shadow",
      selected ? "ring-2 ring-accent" : "", d.external && "opacity-50", d.highlight && "ring-2 ring-amber-400/70")}
      style={{ borderColor: d.color ?? "rgb(var(--line))", borderLeftWidth: 4 }}>
      <Handle type="target" position={Position.Top} className="!h-2 !w-2 !bg-muted" />
      <div className="flex items-center justify-between gap-1">
        <span className="rounded px-1 font-mono text-[9px] font-semibold" style={{ background: `${d.color ?? "#64748b"}33`, color: d.color ?? undefined }}>{d.type}</span>
        <span className="h-2 w-2 rounded-full" title={`${d.status} (${d.status_source?.toLowerCase()})`} style={{ background: STATUS_HEX[d.status ?? "UNKNOWN"] }} />
      </div>
      <div className="mt-1 truncate text-[12px] font-semibold">{d.name}</div>
      <div className="truncate font-mono text-[9.5px] text-muted">{d.site.code}{d.management_ip && ` · ${d.management_ip}`}</div>
      <Handle type="source" position={Position.Bottom} className="!h-2 !w-2 !bg-accent" />
    </div>
  );
});

const nodeTypes = { eq: EquipmentNode };

function toFlow(t: Topo, labels: boolean): { nodes: Node[]; edges: Edge[] } {
  // orient every edge from the core-side device (lower rank / higher on screen) to the access side
  const pos = new Map(t.nodes.map((n) => [n.id, n]));
  t = { ...t, edges: t.edges.map((e) => {
    const a = pos.get(e.source), b = pos.get(e.target);
    const flip = a && b && (a.position.y > b.position.y || (a.position.y === b.position.y && (a.rank ?? 9) > (b.rank ?? 9)));
    return flip ? { ...e, source: e.target, target: e.source, source_interface: e.target_interface, target_interface: e.source_interface } : e;
  }) };
  return {
    nodes: t.nodes.map((n) => ({ id: n.id, type: "eq", position: n.position, data: n as unknown as Record<string, unknown> })),
    edges: t.edges.map((e) => {
      const color = e.status && e.status !== "UNKNOWN" ? STATUS_HEX[e.status] : "rgb(var(--accent))";
      return {
        id: e.id, source: e.source, target: e.target, data: e as unknown as Record<string, unknown>,
        label: labels ? [e.source_interface, human(e.technology), e.target_interface].filter(Boolean).join(" · ") : undefined,
        labelStyle: { fontSize: 9, fill: "rgb(var(--muted))", fontFamily: "JetBrains Mono, monospace" },
        labelBgStyle: { fill: "rgb(var(--panel))" },
        animated: !!e.highlight,
        style: { stroke: e.highlight ? "rgb(var(--accent2))" : color, strokeWidth: e.highlight ? 2.5 : 1.6, strokeDasharray: e.kind === "LOGICAL" || e.kind === "RELATIONSHIP" ? "5 4" : undefined },
      };
    }),
  };
}

function TopologyInner() {
  const [params, setParams] = useSearchParams();
  const mode = params.get("mode") ?? "global";
  const id = params.get("id") ?? "";
  const site = params.get("site_id") ?? "";
  const types = params.get("types") ?? "";
  const { can } = useAuth();
  const { resolved } = useThemeSettings();
  const admin = can("network.manage");
  const [labels, setLabels] = useState(true);
  const url = `/api/topology${qs({ mode, id, site_id: mode === "global" ? site : "", types })}`;
  const { data, error, loading, reload } = useApi<Topo>(mode !== "global" && !id ? null : url);
  const sites = useApi<{ id: number; code: string; name: string }[]>("/api/sites/options");
  const eqTypes = useApi<EquipmentType[]>("/api/equipment-types");
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [dirty, setDirty] = useState(false);
  const [sel, setSel] = useState<TNode | null>(null);
  const [selEdge, setSelEdge] = useState<TEdge | null>(null);
  const [connect, setConnect] = useState<{ a: number; b: number } | null>(null);
  const toast = useToast();
  useCrumbs([{ label: "Network Topology" }]);

  useEffect(() => {
    if (!data) return;
    const f = toFlow(data, labels);
    setNodes(f.nodes); setEdges(f.edges); setDirty(false);
  }, [data, labels, setNodes, setEdges]);

  const setParam = (k: string, v: string) => { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p, { replace: true }); };

  const save = async (reset = false) => {
    if (!data) return;
    try {
      await api.put("/api/topology/layout", { view_key: data.view_key, reset,
        positions: reset ? [] : nodes.filter((n) => !(n.data as unknown as TNode).client).map((n) => ({ equipment_id: (n.data as unknown as TNode).equipment_id, x: n.position.x, y: n.position.y })) });
      toast("ok", reset ? "Layout reset to automatic." : "Layout saved."); setDirty(false); if (reset) reload();
    } catch (e) { toast("err", (e as ApiError).message); }
  };

  const onConnect = useCallback((c: FlowConnection) => {
    if (!admin || !c.source || !c.target || c.source === c.target || !c.source.startsWith("e") || !c.target.startsWith("e")) return;
    setConnect({ a: +c.source.slice(1), b: +c.target.slice(1) });
  }, [admin]);

  const typeList = useMemo(() => new Set(types.split(",").filter(Boolean)), [types]);

  return (
    <div className="-mx-6 -my-6 flex h-[calc(100vh-56px)] flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-line bg-panel px-4 py-2.5">
        <div className="flex rounded-md border border-line p-0.5 text-xs">
          {[["global", "Global"], ["site", "Site"], ["equipment", "Equipment"], ["client", "Client"]].map(([m, l]) => (
            <button key={m} onClick={() => setParams({ mode: m }, { replace: true })} className={cx("rounded px-2.5 py-1", mode === m ? "bg-accent text-white" : "text-muted hover:text-fg")}>{l}</button>))}
        </div>
        {mode === "global" && <select className="input w-auto py-1 text-xs" value={site} onChange={(e) => setParam("site_id", e.target.value)}><option value="">All sites</option>{sites.data?.map((s) => <option key={s.id} value={s.id}>{s.code}</option>)}</select>}
        {mode === "site" && <select className="input w-auto py-1 text-xs" value={id} onChange={(e) => setParam("id", e.target.value)}><option value="">Choose site…</option>{sites.data?.map((s) => <option key={s.id} value={s.id}>{s.code} — {s.name}</option>)}</select>}
        {mode === "equipment" && <EntityPicker<{ id: number; name: string; site: { code: string } }> url="/api/equipment?per_page=200" value={id} onChange={(v) => setParam("id", v)} label={(e: { id: number; name: string; site: { code: string } }) => `${e.name} (${e.site.code})`} />}
        {mode === "client" && <EntityPicker<{ id: number; name: string; reference: string }> url="/api/clients?per_page=200" value={id} onChange={(v) => setParam("id", v)} label={(c: { id: number; name: string; reference: string }) => `${c.name} (${c.reference})`} />}
        <div className="flex flex-wrap gap-1">
          {eqTypes.data?.map((t) => (
            <button key={t.id} onClick={() => { const n = new Set(typeList); if (n.has(t.code)) n.delete(t.code); else n.add(t.code); setParam("types", [...n].join(",")); }}
              className={cx("rounded border px-1.5 py-0.5 font-mono text-[10px]", typeList.has(t.code) ? "border-accent text-accent" : "border-line text-muted")}>{t.code}</button>))}
        </div>
        <label className="ml-auto flex items-center gap-1.5 text-xs text-muted"><input type="checkbox" checked={labels} onChange={(e) => setLabels(e.target.checked)} />Interface labels</label>
        {admin && data && <>
          <button className="btn-secondary py-1 text-xs" onClick={() => save(true)}><RotateCcw className="h-3.5 w-3.5" />Auto layout</button>
          <button className="btn-primary py-1 text-xs" disabled={!dirty} onClick={() => save()}><Save className="h-3.5 w-3.5" />Save layout</button></>}
      </div>
      <div className="relative flex-1">
        {error ? <div className="p-6"><ErrorBox error={error} onRetry={reload} /></div>
          : mode !== "global" && !id ? <div className="py-20 text-center text-muted">Choose a {mode} to display its topology.</div>
          : loading && !data ? <Loading /> : data && !data.nodes.length ? <div className="py-20 text-center text-muted">No documented equipment for this view.</div> : (
          <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} onNodesChange={(c) => { onNodesChange(c); if (c.some((x) => x.type === "position" && !x.dragging)) setDirty(true); }}
            onEdgesChange={onEdgesChange} onConnect={onConnect} nodesConnectable={admin} fitView minZoom={0.1} proOptions={{ hideAttribution: true }}
            onNodeClick={(_, n) => { setSel(n.data as unknown as TNode); setSelEdge(null); }} onEdgeClick={(_, e) => { setSelEdge(e.data as unknown as TEdge); setSel(null); }}
            onPaneClick={() => { setSel(null); setSelEdge(null); }} colorMode={resolved}>
            <Background gap={22} size={1} color="rgb(var(--line))" />
            <Controls showInteractive={false} />
            <MiniMap pannable zoomable nodeColor={(n) => ((n.data as unknown as TNode).color as string) ?? "#64748b"} maskColor="rgba(0,0,0,0.5)" style={{ background: "rgb(var(--panel))" }} />
          </ReactFlow>
        )}
        <div className="pointer-events-none absolute bottom-3 left-14 text-[11px] text-muted">
          {admin ? "Drag nodes and save the layout · drag from a node's bottom handle to another node to document a connection" : "Read-only view of documented connections"} · dashed = logical / relationship · dot = manual status
        </div>
        {(sel || selEdge) && (
          <div className="card absolute right-4 top-4 w-80 p-4 shadow-2xl">
            <button className="btn-ghost absolute right-2 top-2 p-1" onClick={() => { setSel(null); setSelEdge(null); }}><X className="h-4 w-4" /></button>
            {sel && !sel.client && <>
              <div className="font-semibold">{sel.name}</div><div className="mb-2 text-xs text-muted">{sel.type_name} · {sel.site.code}</div>
              <dl className="text-sm"><KV label="Status" value={sel.status && <StatusBadge status={sel.status} source={sel.status_source as "MANUAL"} />} /><KV label="Hostname" value={sel.hostname} mono /><KV label="Mgmt IP" value={sel.management_ip} mono /></dl>
              <div className="mt-3 flex gap-2"><Link className="btn-primary flex-1 text-xs" to={`/equipment/${sel.equipment_id}`}>Details</Link>
                <button className="btn-secondary flex-1 text-xs" onClick={() => setParams({ mode: "equipment", id: String(sel.equipment_id) })}>Focus</button></div>
            </>}
            {sel?.client && <><div className="font-semibold">{sel.name}</div><div className="text-xs text-muted">{sel.service?.type} {sel.service?.reference}</div></>}
            {selEdge && <>
              <div className="font-semibold">{human(selEdge.technology)} link</div><div className="mb-2 text-xs text-muted">{human(selEdge.kind)}</div>
              <dl className="text-sm"><KV label="Source port" value={selEdge.source_interface} mono /><KV label="Target port" value={selEdge.target_interface} mono />
                <KV label="Bandwidth" value={selEdge.bandwidth_mbps && `${selEdge.bandwidth_mbps} Mbps`} />{selEdge.status && <KV label="Status" value={<StatusBadge status={selEdge.status} />} />}</dl>
            </>}
          </div>
        )}
      </div>
      {connect && <NewLink a={connect.a} b={connect.b} onClose={() => setConnect(null)} onSaved={reload} />}
    </div>
  );
}

function EntityPicker<T extends { id: number }>({ url, value, onChange, label }: { url: string; value: string; onChange: (v: string) => void; label: (x: T) => string }) {
  const { data } = useApi<{ items: T[] }>(url);
  return <select className="input w-auto max-w-[260px] py-1 text-xs" value={value} onChange={(e) => onChange(e.target.value)}>
    <option value="">Choose…</option>{data?.items.map((x) => <option key={x.id} value={x.id}>{label(x)}</option>)}</select>;
}

function NewLink({ a, b, onClose, onSaved }: { a: number; b: number; onClose: () => void; onSaved: () => void }) {
  const ia = useApi<{ items: Iface[] }>(`/api/equipment/${a}/interfaces`);
  const ib = useApi<{ items: Iface[] }>(`/api/equipment/${b}/interfaces`);
  const opts = (l?: Iface[]) => (l ?? []).map((i) => [i.id, `${i.name}${i.connections?.length ? " — already cabled" : ""}`] as [number, string]);
  return (
    <FormModal open onClose={onClose} onSaved={onSaved} wide title="Document connection" url="/api/connections"
      intro={`${ia.data?.items[0]?.equipment.name ?? "Source"} → ${ib.data?.items[0]?.equipment.name ?? "target"}`}
      initial={{ a_equipment_id: a, b_equipment_id: b, kind: "PHYSICAL", technology: "FIBER" }}
      fields={[
        { k: "a_interface_id", label: "Source interface", type: "select", options: opts(ia.data?.items) },
        { k: "b_interface_id", label: "Target interface", type: "select", options: opts(ib.data?.items) },
        { k: "kind", label: "Kind", type: "select", options: ["PHYSICAL", "LOGICAL"], required: true },
        { k: "technology", label: "Technology", type: "select", options: LINK_TECHNOLOGIES, required: true },
        { k: "bandwidth_mbps", label: "Bandwidth (Mbps)", type: "number" }, { k: "description", label: "Description" },
      ]} />
  );
}

export default function TopologyPage() {
  return <ReactFlowProvider><TopologyInner /></ReactFlowProvider>;
}
