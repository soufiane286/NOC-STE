import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Check, CheckCircle2, ChevronLeft, ChevronRight, Clock, MessageSquareWarning, Plus, XCircle } from "lucide-react";
import { api, ApiError, qs } from "../lib/api";
import { useApi, useDebounced } from "../lib/hooks";
import { useAuth } from "../lib/auth";
import { RES_STATUSES, SERVICE_TYPES, type Client, type Equipment, type Iface, type Page, type Reservation, type Scope, type Service, type Subnet, type Vlan } from "../lib/types";
import { useCrumbs } from "../components/Layout";
import { cx, Empty, ErrorBox, Field, fmtDate, human, KV, Loading, Modal, PageHeader, Pagination, Pill, Spinner, stateHex, StatusBadge, useToast } from "../components/ui";
import { ReservationTable } from "./Clients";
import { SelectionBar, useBulk, useSelection } from "../components/Bulk";

export default function ReservationsPage() {
  useCrumbs([{ label: "Resource Reservations" }]);
  const { user } = useAuth();
  const [sp] = useSearchParams();
  const [status, setStatus] = useState(sp.get("status") ?? "");
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [mine, setMine] = useState(user?.role === "USER");
  const [page, setPage] = useState(1);
  const { data, error, loading, reload } = useApi<Page<Reservation>>(`/api/reservations${qs({ status, q: dq, mine: mine ? 1 : "", page })}`);
  return (
    <>
      <PageHeader title="Resource Reservations" subtitle={user?.role === "USER" ? "Your submissions and their approval status." : "All client access submissions and resource holds."}
        actions={<Link to="/reservations/new" className="btn-primary"><Plus className="h-4 w-4" />New client access</Link>} />
      <div className="card">
        <div className="flex flex-wrap gap-2 border-b border-line p-3">
          <input className="input max-w-xs" placeholder="Reference, client, service ref…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
          <select className="input w-auto" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
            <option value="">All statuses</option>{RES_STATUSES.map((s) => <option key={s} value={s}>{human(s)}</option>)}</select>
          {user?.role !== "USER" && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} />Only mine</label>}
        </div>
        {error ? <div className="p-4"><ErrorBox error={error} onRetry={reload} /></div> : loading && !data ? <Loading /> : <ReservationTable items={data?.items ?? []} showSubmitter={user?.role !== "USER"} />}
        {data && <Pagination page={data.page} pages={data.pages} total={data.total} onPage={setPage} />}
      </div>
    </>
  );
}

export function ApprovalsPage() {
  useCrumbs([{ label: "Approval Center" }]);
  const { user } = useAuth();
  const { data, error, loading, reload } = useApi<{ items: Reservation[]; total: number }>("/api/approvals");
  const sel = useSelection((data?.items ?? []).map((r) => r.id));
  const bulk = useBulk("reservations", () => { sel.clear(); reload(); });
  const [rejectOpen, setRejectOpen] = useState(false);
  const [note, setNote] = useState("");
  const corrections = useApi<Page<Reservation>>("/api/reservations?status=CORRECTION_REQUESTED&per_page=50");
  return (
    <>
      <PageHeader title="Approval Center"
        subtitle={user?.role === "ADMIN" ? "You can approve Manager and User submissions." : user?.role === "MANAGER" ? "You can approve User submissions. Your own submissions go to the Administrator." : "Users submit requests; approvals are made by Managers and the Administrator."} />
      <h2 className="mb-2 text-sm font-semibold">Waiting for your decision <span className="text-muted">({data?.total ?? 0})</span></h2>
      <div className="card mb-6">
        <SelectionBar s={sel} total={data?.total} pageCount={data?.items.length ?? 0} busy={bulk.busy}>
          <button className="btn-primary bg-none bg-emerald-600 py-1 text-xs" onClick={() => bulk.run("approve", [...sel.selected], {}, "Approved")}><CheckCircle2 className="h-3.5 w-3.5" />Approve selected</button>
          <button className="btn-danger py-1 text-xs" onClick={() => setRejectOpen(true)}><XCircle className="h-3.5 w-3.5" />Reject selected</button>
        </SelectionBar>
        {error ? <div className="p-4"><ErrorBox error={error} onRetry={reload} /></div> : loading && !data ? <Loading /> : <ReservationTable items={data?.items ?? []} sel={sel} />}
      </div>
      <Modal open={rejectOpen} onClose={() => setRejectOpen(false)} title={`Reject ${sel.count} submission(s)`}
        footer={<><button className="btn-secondary" onClick={() => setRejectOpen(false)}>Back</button>
          <button className="btn-danger" disabled={!note.trim()} onClick={async () => { setRejectOpen(false); await bulk.run("reject", [...sel.selected], { note }, "Rejected"); setNote(""); }}>Reject</button></>}>
        <p className="mb-3 text-sm text-muted">Held resources are released. The same reason is sent to every submitter.</p>
        <Field label="Reason (required)"><textarea className="input min-h-[90px]" value={note} onChange={(e) => setNote(e.target.value)} /></Field>
      </Modal>
      <h2 className="mb-2 text-sm font-semibold">Returned for correction</h2>
      <div className="card">{corrections.data ? <ReservationTable items={corrections.data.items} /> : <Loading />}</div>
    </>
  );
}

// ---------------------------------------------------------------- detail

export function ReservationDetail() {
  const id = Number(useParams().id);
  const { data: r, error, reload } = useApi<Reservation>(`/api/reservations/${id}`);
  const [decision, setDecision] = useState<"approve" | "reject" | "request-correction" | "cancel" | "activate" | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const nav = useNavigate();
  useCrumbs([{ label: "Resource Reservations", to: "/reservations" }, { label: r?.reference ?? "…" }]);
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!r) return <Loading />;

  const act = async () => {
    setBusy(true);
    try {
      await api.post(`/api/reservations/${r.id}/${decision}`, { note });
      toast("ok", { approve: "Approved — resources assigned.", reject: "Rejected — resources released.", "request-correction": "Returned for correction.",
        cancel: "Cancelled — resources released.", activate: "Activated — resources assigned." }[decision!]);
      setDecision(null); setNote(""); reload();
    } catch (e) { toast("err", (e as ApiError).message); reload(); setDecision(null); }
    finally { setBusy(false); }
  };
  const needsNote = decision === "reject" || decision === "request-correction";
  const pv = r.proposed_values ?? {};

  return (
    <>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-3"><h1 className="mono text-xl font-semibold">{r.reference}</h1><Pill value={r.status} /><span className="text-sm text-muted">{human(r.kind)}</span></div>
          <div className="mt-1 text-sm text-muted">Submitted by {r.submitted_by.full_name} ({human(r.submitter_role)}) · {fmtDate(r.submitted_at)}
            {r.expires_at && <> · <Clock className="inline h-3.5 w-3.5" /> hold expires {fmtDate(r.expires_at)}</>}</div>
        </div>
        <div className="flex flex-wrap gap-2">
          {r.can_review && <>
            <button className="btn-primary bg-emerald-600 hover:bg-emerald-500" onClick={() => setDecision("approve")}><CheckCircle2 className="h-4 w-4" />Approve</button>
            <button className="btn-secondary" onClick={() => setDecision("request-correction")}><MessageSquareWarning className="h-4 w-4" />Request correction</button>
            <button className="btn-danger" onClick={() => setDecision("reject")}><XCircle className="h-4 w-4" />Reject</button></>}
          {r.can_activate && <button className="btn-primary" onClick={() => setDecision("activate")}>Activate assignment</button>}
          {r.can_edit && <button className="btn-secondary" onClick={() => nav(`/reservations/${r.id}/edit`)}>{r.status === "CORRECTION_REQUESTED" ? "Correct & resubmit" : "Edit"}</button>}
          {r.can_cancel && <button className="btn-secondary text-red-400" onClick={() => setDecision("cancel")}>Cancel</button>}
        </div>
      </div>
      {r.status === "CORRECTION_REQUESTED" && r.decision_note && <div className="mb-4 rounded-md border border-orange-500/40 bg-orange-500/10 px-4 py-3 text-sm"><b>Correction requested by {r.reviewer?.username}:</b> {r.decision_note}</div>}
      {r.status === "REJECTED" && <div className="mb-4 rounded-md border border-red-500/40 bg-red-500/10 px-4 py-3 text-sm"><b>Rejected by {r.reviewer?.username}:</b> {r.decision_note}</div>}

      <div className="grid gap-4 lg:grid-cols-3">
        <section className="card p-4 lg:col-span-2">
          <h2 className="mb-2 text-sm font-semibold">{r.kind === "NEW_ACCESS" ? "Requested resources" : "Change"}</h2>
          {r.kind !== "NEW_ACCESS" && r.previous_values && (
            <table className="mb-4 w-full text-sm"><thead><tr><th className="th">Field</th><th className="th">Current (official)</th><th className="th">Proposed</th></tr></thead>
              <tbody className="divide-y divide-line/60">{Object.keys({ ...r.previous_values, ...pv }).filter((k) => k !== "status").map((k) => (
                <tr key={k}><td className="td text-muted">{human(k)}</td><td className="td mono">{fmtVal(r.previous_values![k])}</td>
                  <td className={cx("td mono", k in pv && "font-medium text-accent")}>{k in pv ? fmtVal(pv[k]) : "unchanged"}</td></tr>))}</tbody></table>
          )}
          <dl className="grid gap-x-8 md:grid-cols-2">
            <div>
              <KV label="Client" value={r.client ? <Link className="hover:text-accent" to={`/clients/${r.client.id}`}>{r.client.name} ({r.client.reference})</Link> : r.client_label} />
              <KV label="Service" value={`${human(r.service_type)}${r.service?.reference ? ` · ${r.service.reference}` : r.service_reference ? ` · ${r.service_reference}` : ""}`} />
              <KV label="Bandwidth" value={r.bandwidth_mbps && `${r.bandwidth_mbps} Mbps`} />
              <KV label="Description" value={r.description} />
            </div>
            <div>
              <KV label="Site" value={r.site && <Link className="hover:text-accent" to={`/sites/${r.site.id}`}>{r.site.code} — {r.site.name}</Link>} />
              <KV label="Equipment" value={r.equipment && <Link className="hover:text-accent" to={`/equipment/${r.equipment.id}`}>{r.equipment.name} ({r.equipment.type})</Link>} />
              <KV label="Interface" value={r.interface?.name} mono />
              <KV label="VLAN" value={r.vlan && `${r.vlan.vlan_id} · ${r.vlan_scope?.name ?? ""}`} mono />
              <KV label="IP address" value={r.ip_address && `${r.ip_address}${r.ip_subnet ? ` (${r.ip_subnet.cidr})` : ""}`} mono />
            </div>
          </dl>
          {r.notes && <div className="mt-3 border-t border-line pt-3 text-sm"><span className="text-muted">Notes: </span>{r.notes}</div>}
          {r.client_access_id && r.client && <Link className="mt-3 inline-block text-sm text-accent" to={`/clients/${r.client.id}`}>Open the official client access →</Link>}
        </section>
        <section className="card p-4">
          <h2 className="mb-3 text-sm font-semibold">History</h2>
          <ol className="relative space-y-4 border-l border-line pl-4">
            {r.history?.map((h) => (
              <li key={h.id}>
                <span className="absolute -left-[5px] mt-1.5 h-2.5 w-2.5 rounded-full" style={{ background: stateHex(h.to_status ?? "") }} />
                <div className="text-sm"><b>{human(h.action)}</b> <span className="text-muted">by {h.username}</span></div>
                <div className="text-xs text-muted">{fmtDate(h.created_at)}{h.to_status && ` → ${human(h.to_status)}`}</div>
                {h.note && <div className="mt-1 rounded bg-panel2 px-2 py-1 text-xs">{h.note}</div>}
              </li>))}
          </ol>
        </section>
      </div>

      <Modal open={!!decision} onClose={() => setDecision(null)} title={decision ? human(decision.replace("-", " ")) + ` ${r.reference}` : ""}
        footer={<><button className="btn-secondary" onClick={() => setDecision(null)}>Back</button>
          <button className={decision === "reject" || decision === "cancel" ? "btn-danger" : "btn-primary"} disabled={busy || (needsNote && !note.trim())} onClick={act}>
            {busy && <Spinner className="h-4 w-4 text-white" />}Confirm</button></>}>
        <p className="mb-3 text-sm text-muted">{{
          approve: "The held resources become the official client assignment.", reject: "The held port, VLAN and IP are released immediately.",
          "request-correction": "The resources stay held while the submitter corrects the request.", cancel: "The held resources are released.",
          activate: "The reserved resources become the official assignment.", }[decision ?? "approve"]}</p>
        <Field label={needsNote ? "Reason (required)" : "Note (optional)"}><textarea className="input min-h-[90px]" value={note} onChange={(e) => setNote(e.target.value)} /></Field>
      </Modal>
    </>
  );
}

const fmtVal = (v: unknown) => (v === null || v === undefined || v === "" ? "—" : Array.isArray(v) ? v.join(", ") || "—" : String(v));

// ---------------------------------------------------------------- wizard

const STEPS = ["Site", "Equipment", "Interface", "VLAN scope", "VLAN", "Client & service", "Preview", "Submit"];
type SiteOpt = { id: number; code: string; name: string; city: string | null };
interface Draft {
  site?: SiteOpt; equipment?: Equipment; iface?: Iface; scope?: Scope | null; vlan?: Vlan | null;
  clientMode: "existing" | "new"; client?: Client | null; newClient: Record<string, string>;
  service_type: string; service_id: string; service_reference: string; bandwidth_mbps: string;
  ip_subnet_id: string; ip_address: string; description: string; notes: string; auto_assign: boolean;
}

export function ReservationWizard() {
  const { id: editId } = useParams();
  const [params] = useSearchParams();
  const { user } = useAuth();
  const nav = useNavigate();
  const toast = useToast();
  const [step, setStep] = useState(0);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [d, setD] = useState<Draft>({ clientMode: "existing", newClient: { name: "", reference: "" }, service_type: "ETHERNET_ACCESS", service_id: "",
    service_reference: "", bandwidth_mbps: "", ip_subnet_id: "", ip_address: "", description: "", notes: "", auto_assign: true });
  const set = (p: Partial<Draft>) => setD((x) => ({ ...x, ...p }));
  useCrumbs([{ label: "Resource Reservations", to: "/reservations" }, { label: editId ? "Correct submission" : "New client access" }]);

  // prefill: client from URL, or a submission being corrected
  const preClient = params.get("client_id");
  useEffect(() => {
    if (preClient) api.get<Client>(`/api/clients/${preClient}`).then((c) => set({ client: c, clientMode: "existing" })).catch(() => {});
  }, [preClient]);
  useEffect(() => {
    if (!editId) return;
    (async () => {
      const r = await api.get<Reservation>(`/api/reservations/${editId}`);
      const [eq, ifs] = await Promise.all([api.get<Equipment>(`/api/equipment/${r.equipment!.id}`), api.get<{ items: Iface[] }>(`/api/equipment/${r.equipment!.id}/interfaces`)]);
      const scopes = await api.get<Scope[]>(`/api/vlan-scopes/compatible?equipment_id=${r.equipment!.id}`);
      const client = r.client ? await api.get<Client>(`/api/clients/${r.client.id}`) : null;
      setD((x) => ({ ...x, site: r.site ? { ...r.site, city: null } : undefined, equipment: eq, iface: ifs.items.find((i) => i.id === r.interface?.id),
        scope: scopes.find((s) => s.id === r.vlan_scope?.id) ?? null, vlan: r.vlan ? ({ id: r.vlan.id, vlan_id: r.vlan.vlan_id } as Vlan) : null,
        clientMode: client ? "existing" : "new", client, newClient: r.new_client ?? { name: "", reference: "" }, service_type: r.service_type,
        service_id: r.service ? String(r.service.id) : "", service_reference: r.service_reference ?? "", bandwidth_mbps: r.bandwidth_mbps ? String(r.bandwidth_mbps) : "",
        ip_subnet_id: r.ip_subnet ? String(r.ip_subnet.id) : "", ip_address: r.ip_address ?? "", description: r.description ?? "", notes: r.notes ?? "" }));
      setStep(6);
    })().catch((e) => toast("err", (e as ApiError).message));
  }, [editId]); // eslint-disable-line react-hooks/exhaustive-deps

  const canNext = [!!d.site, !!d.equipment, !!d.iface, d.scope !== undefined, d.scope === null || !!d.vlan,
    d.clientMode === "existing" ? !!d.client : !!(d.newClient.name && d.newClient.reference), true, true][step];

  const body = () => ({
    client_id: d.clientMode === "existing" ? d.client?.id : null,
    new_client: d.clientMode === "new" ? d.newClient : undefined,
    service_type: d.service_type, service_id: d.service_id || null, service_reference: d.service_id ? null : d.service_reference || null,
    site_id: d.site?.id, equipment_id: d.equipment?.id, interface_id: d.iface?.id,
    vlan_scope_id: d.scope?.id ?? null, vlan_inventory_id: d.vlan?.id ?? null,
    ip_subnet_id: d.ip_subnet_id || null, ip_address: d.ip_address || null, bandwidth_mbps: d.bandwidth_mbps || null,
    description: d.description || null, notes: d.notes || null, auto_assign: d.auto_assign,
  });

  const submit = async () => {
    setBusy(true);
    setErrors({});
    try {
      const r = editId ? await api.put<Reservation>(`/api/reservations/${editId}`, body()) : await api.post<Reservation>("/api/reservations", body());
      toast("ok", r.status === "ASSIGNED" ? "Assigned." : r.status === "RESERVED" ? "Resources reserved." : "Submitted for approval.");
      nav(`/reservations/${r.id}`);
    } catch (e) {
      const ae = e as ApiError;
      setErrors(ae.fields ?? {});
      toast("err", ae.message);
      const f = Object.keys(ae.fields ?? {});
      if (f.includes("interface_id")) setStep(2); else if (f.some((k) => k.startsWith("vlan"))) setStep(4);
    } finally { setBusy(false); }
  };

  return (
    <>
      <PageHeader title={editId ? "Correct submission" : "New client access"} subtitle={user?.role === "ADMIN" ? "As Administrator you can assign immediately or hold the resources." : "Selected resources are held while the request waits for approval."} />
      <ol className="mb-5 flex flex-wrap gap-1">
        {STEPS.map((s, i) => (
          <li key={s}><button disabled={i > step && !canNext} onClick={() => i <= step && setStep(i)}
            className={cx("flex items-center gap-1.5 rounded-full px-3 py-1 text-xs", i === step ? "bg-accent text-white" : i < step ? "bg-accent/15 text-accent" : "bg-panel2 text-muted")}>
            {i < step ? <Check className="h-3 w-3" /> : <span className="tabular-nums">{i + 1}</span>}{s}</button></li>
        ))}
      </ol>
      <div className="card min-h-[340px] p-5">
        {step === 0 && <PickSite value={d.site} onPick={(site) => { set({ site, equipment: undefined, iface: undefined, scope: undefined, vlan: undefined }); setStep(1); }} />}
        {step === 1 && d.site && <PickEquipment siteId={d.site.id} value={d.equipment} onPick={(equipment) => { set({ equipment, iface: undefined, scope: undefined, vlan: undefined }); setStep(2); }} />}
        {step === 2 && d.equipment && <PickInterface equipmentId={d.equipment.id} value={d.iface} error={errors.interface_id} onPick={(iface) => { set({ iface }); setStep(3); }} />}
        {step === 3 && d.equipment && <PickScope equipmentId={d.equipment.id} value={d.scope} onPick={(scope) => { set({ scope, vlan: null }); setStep(scope ? 4 : 5); }} />}
        {step === 4 && d.scope && <PickVlan scope={d.scope} value={d.vlan} error={errors.vlan_inventory_id} onPick={(vlan) => { set({ vlan }); setStep(5); }} />}
        {step === 5 && <ClientStep d={d} set={set} errors={errors} />}
        {step >= 6 && <Preview d={d} />}
        {step === 7 && user?.role === "ADMIN" && !editId && (
          <div className="mt-4 flex gap-4 text-sm">
            <label className="flex items-center gap-2"><input type="radio" checked={d.auto_assign} onChange={() => set({ auto_assign: true })} />Assign now (official access)</label>
            <label className="flex items-center gap-2"><input type="radio" checked={!d.auto_assign} onChange={() => set({ auto_assign: false })} />Hold as RESERVED</label>
          </div>
        )}
        {Object.keys(errors).length > 0 && <div className="mt-4 rounded-md bg-red-500/10 px-3 py-2 text-sm text-red-400">{Object.values(errors).join(" ")}</div>}
      </div>
      <div className="mt-4 flex justify-between">
        <button className="btn-secondary" disabled={step === 0} onClick={() => setStep(step === 5 && d.scope === null ? 3 : step - 1)}><ChevronLeft className="h-4 w-4" />Back</button>
        {step < 7 ? <button className="btn-primary" disabled={!canNext} onClick={() => setStep(step + 1)}>Next<ChevronRight className="h-4 w-4" /></button>
          : <button className="btn-primary" disabled={busy} onClick={submit}>{busy && <Spinner className="h-4 w-4 text-white" />}
            {editId ? "Resubmit" : user?.role === "ADMIN" ? (d.auto_assign ? "Assign" : "Reserve") : "Submit for approval"}</button>}
      </div>
    </>
  );
}

function Choice({ active, onClick, children, disabled, title }: { active?: boolean; onClick: () => void; children: React.ReactNode; disabled?: boolean; title?: string }) {
  return <button disabled={disabled} title={title} onClick={onClick} className={cx("rounded-md border p-3 text-left transition-colors disabled:cursor-not-allowed disabled:opacity-40",
    active ? "border-accent bg-accent/10" : "border-line hover:border-accent/50 hover:bg-panel2")}>{children}</button>;
}

function PickSite({ value, onPick }: { value?: SiteOpt; onPick: (s: SiteOpt) => void }) {
  const { data } = useApi<SiteOpt[]>("/api/sites/options");
  const [q, setQ] = useState("");
  const list = (data ?? []).filter((s) => !q || `${s.code} ${s.name} ${s.city ?? ""}`.toLowerCase().includes(q.toLowerCase()));
  return (<>
    <h3 className="mb-3 font-medium">Select the site</h3>
    <input className="input mb-3 max-w-sm" placeholder="Filter sites…" value={q} onChange={(e) => setQ(e.target.value)} autoFocus />
    {!data ? <Loading /> : !list.length ? <Empty title="No sites" /> : <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
      {list.map((s) => <Choice key={s.id} active={value?.id === s.id} onClick={() => onPick(s)}><div className="font-medium">{s.name}</div><div className="mono text-xs text-muted">{s.code} {s.city && `· ${s.city}`}</div></Choice>)}</div>}
  </>);
}

function PickEquipment({ siteId, value, onPick }: { siteId: number; value?: Equipment; onPick: (e: Equipment) => void }) {
  const { data } = useApi<Page<Equipment>>(`/api/equipment?site_id=${siteId}&per_page=200&sort=type`);
  return (<>
    <h3 className="mb-1 font-medium">Select the equipment</h3><p className="mb-3 text-sm text-muted">Choose the access device manually — nothing is selected automatically.</p>
    {!data ? <Loading /> : !data.items.length ? <Empty title="No equipment at this site" /> : <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
      {data.items.map((e) => <Choice key={e.id} active={value?.id === e.id} onClick={() => onPick(e)}>
        <div className="flex items-center justify-between"><span className="font-medium">{e.name}</span><StatusBadge status={e.status} /></div>
        <div className="text-xs text-muted">{e.equipment_type.name}{e.hostname && ` · ${e.hostname}`}</div></Choice>)}</div>}
  </>);
}

function PickInterface({ equipmentId, value, onPick, error }: { equipmentId: number; value?: Iface; onPick: (i: Iface) => void; error?: string }) {
  const { data } = useApi<{ items: Iface[]; counts: Record<string, number> }>(`/api/equipment/${equipmentId}/interfaces`);
  return (<>
    <h3 className="mb-1 font-medium">Select the interface</h3>
    <p className="mb-3 text-sm text-muted">Only FREE ports (and shared trunk ports) can be requested. {data && `${data.counts.FREE} free of ${data.items.length}.`}</p>
    {error && <div className="mb-3 text-sm text-red-400">{error}</div>}
    {!data ? <Loading /> : !data.items.length ? <Empty title="This equipment has no documented interfaces" /> : <div className="grid gap-1.5 sm:grid-cols-3 lg:grid-cols-6">
      {data.items.map((i) => {
        const uplink = !i.is_shared && !!i.connections?.some((c) => c.kind === "PHYSICAL");
        const ok = !uplink && (i.allocation_status === "FREE" || (i.is_shared && ["FREE", "RESERVED", "ASSIGNED"].includes(i.allocation_status) && i.admin_status === "UP"));
        return <Choice key={i.id} active={value?.id === i.id} disabled={!ok} onClick={() => onPick(i)}
          title={uplink ? `Infrastructure link to ${i.connections![0].equipment.name}` : i.client ? `Used by ${i.client.name}` : human(i.allocation_status)}>
          <div className="mono text-sm">{i.name}</div>
          <div className="mt-1 flex items-center gap-1 text-[10px]"><span className="h-2 w-2 rounded-sm" style={{ background: stateHex(i.allocation_status) }} />{uplink ? `uplink → ${i.connections![0].equipment.name}` : human(i.allocation_status)}{i.is_shared && " · shared"}</div>
        </Choice>;
      })}</div>}
  </>);
}

function PickScope({ equipmentId, value, onPick }: { equipmentId: number; value?: Scope | null; onPick: (s: Scope | null) => void }) {
  const { data } = useApi<Scope[]>(`/api/vlan-scopes/compatible?equipment_id=${equipmentId}`);
  return (<>
    <h3 className="mb-1 font-medium">Select the VLAN allocation scope</h3><p className="mb-3 text-sm text-muted">Scopes that govern VLANs on this device under the configured policies.</p>
    {!data ? <Loading /> : <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
      {data.map((s) => <Choice key={s.id} active={value?.id === s.id} onClick={() => onPick(s)}>
        <div className="font-medium">{s.name}</div><div className="text-xs text-muted">{s.reason} · {s.reuse_policy.toLowerCase()}</div>
        <div className="mt-1 text-xs text-emerald-500">{s.counts?.AVAILABLE ?? 0} available</div></Choice>)}
      <Choice active={value === null} onClick={() => onPick(null)}><div className="font-medium">No VLAN</div><div className="text-xs text-muted">e.g. untagged or TDM/E1 service</div></Choice>
      {!data.length && <div className="text-sm text-amber-500 sm:col-span-2">No VLAN scope applies to this equipment yet. The Administrator can define one in VLAN Management.</div>}
    </div>}
  </>);
}

function PickVlan({ scope, value, onPick, error }: { scope: Scope; value?: Vlan | null; onPick: (v: Vlan) => void; error?: string }) {
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const { data } = useApi<{ items: Vlan[] }>(`/api/vlans/allocatable${qs({ scope_id: scope.id, q: dq })}`);
  return (<>
    <h3 className="mb-1 font-medium">Select a VLAN in {scope.name}</h3>
    <p className="mb-3 text-sm text-muted">{scope.reuse_policy === "SHARED" ? "Shared scope: assigned VLANs may be reused." : "Only AVAILABLE VLANs are offered. Unverified VLANs (needs validation) are never offered."}</p>
    {error && <div className="mb-3 text-sm text-red-400">{error}</div>}
    <input className="input mb-3 max-w-[160px]" placeholder="VLAN ID" value={q} onChange={(e) => setQ(e.target.value)} />
    {!data ? <Loading /> : !data.items.length ? <Empty title="No allocatable VLAN" /> : <div className="grid grid-cols-4 gap-1.5 sm:grid-cols-8 lg:grid-cols-12">
      {data.items.map((v) => <Choice key={v.id} active={value?.id === v.id} onClick={() => onPick(v)}><div className="mono text-center text-sm">{v.vlan_id}</div>
        {v.status !== "AVAILABLE" && <div className="text-center text-[9px] text-muted">{human(v.status)}</div>}</Choice>)}</div>}
  </>);
}

function ClientStep({ d, set, errors }: { d: Draft; set: (p: Partial<Draft>) => void; errors: Record<string, string> }) {
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const clients = useApi<Page<Client>>(d.clientMode === "existing" ? `/api/clients${qs({ q: dq, per_page: 8 })}` : null);
  const services = useApi<Page<Service>>(d.client ? `/api/services?client_id=${d.client.id}&per_page=100` : null);
  const pools = useApi<Page<Subnet>>("/api/subnets?pool=1&per_page=200");
  const pool = useMemo(() => pools.data?.items.find((p) => String(p.id) === d.ip_subnet_id), [pools.data, d.ip_subnet_id]);
  const pickPool = async (id: string) => {
    set({ ip_subnet_id: id });
    if (id) { const free = await api.get<string[]>(`/api/subnets/${id}/free?count=1`); set({ ip_subnet_id: id, ip_address: free[0] ?? "" }); }
  };
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div>
        <h3 className="mb-3 font-medium">Client</h3>
        <div className="mb-3 flex gap-4 text-sm">
          <label className="flex items-center gap-2"><input type="radio" checked={d.clientMode === "existing"} onChange={() => set({ clientMode: "existing" })} />Existing client</label>
          <label className="flex items-center gap-2"><input type="radio" checked={d.clientMode === "new"} onChange={() => set({ clientMode: "new", client: null, service_id: "" })} />New client</label>
        </div>
        {d.clientMode === "existing" ? (<>
          {d.client ? <div className="mb-2 flex items-center justify-between rounded-md border border-accent bg-accent/10 px-3 py-2"><span>{d.client.name} <span className="mono text-muted">{d.client.reference}</span></span>
            <button className="text-xs text-accent" onClick={() => set({ client: null, service_id: "" })}>change</button></div> : (<>
            <input className="input mb-2" placeholder="Search client name or reference" value={q} onChange={(e) => setQ(e.target.value)} />
            <div className="space-y-1">{clients.data?.items.map((c) => <button key={c.id} className="block w-full rounded px-2 py-1.5 text-left hover:bg-panel2" onClick={() => set({ client: c })}>{c.name} <span className="mono text-xs text-muted">{c.reference}</span></button>)}</div></>)}
        </>) : (
          <div className="grid gap-3 sm:grid-cols-2">
            {[["name", "Client name *"], ["reference", "Client reference *"], ["contact_name", "Contact"], ["contact_phone", "Phone"], ["contact_email", "E-mail"], ["address", "Address"]].map(([k, l]) => (
              <Field key={k} label={l} error={errors[`new_client.${k}`]}><input className="input" value={d.newClient[k] ?? ""} onChange={(e) => set({ newClient: { ...d.newClient, [k]: e.target.value } })} /></Field>))}
          </div>
        )}
      </div>
      <div>
        <h3 className="mb-3 font-medium">Service & addressing</h3>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Service type *"><select className="input" value={d.service_type} disabled={!!d.service_id} onChange={(e) => set({ service_type: e.target.value })}>{SERVICE_TYPES.map((t) => <option key={t} value={t}>{human(t)}</option>)}</select></Field>
          {d.client && <Field label="Existing service"><select className="input" value={d.service_id} onChange={(e) => {
            const s = services.data?.items.find((x) => String(x.id) === e.target.value); set({ service_id: e.target.value, service_type: s?.service_type ?? d.service_type });
          }}><option value="">— new service —</option>{services.data?.items.map((s) => <option key={s.id} value={s.id}>{s.service_type} {s.reference}</option>)}</select></Field>}
          {!d.service_id && <Field label="Service / ND reference" error={errors.service_reference} hint="Generated if empty."><input className="input mono" value={d.service_reference} onChange={(e) => set({ service_reference: e.target.value })} /></Field>}
          <Field label="Bandwidth (Mbps)" error={errors.bandwidth_mbps}><input className="input mono" value={d.bandwidth_mbps} onChange={(e) => set({ bandwidth_mbps: e.target.value })} /></Field>
          <Field label="IP pool"><select className="input" value={d.ip_subnet_id} onChange={(e) => pickPool(e.target.value)}><option value="">No IP</option>
            {pools.data?.items.map((p) => <option key={p.id} value={p.id}>{p.cidr} {p.name ? `· ${p.name}` : ""} ({p.free ?? "?"} free)</option>)}</select></Field>
          <Field label="IP address" error={errors.ip_address} hint={pool ? `Proposed: first free address in ${pool.cidr}` : undefined}><input className="input mono" value={d.ip_address} onChange={(e) => set({ ip_address: e.target.value })} /></Field>
          <Field label="Description" className="sm:col-span-2"><input className="input" value={d.description} onChange={(e) => set({ description: e.target.value })} /></Field>
          <Field label="Notes for the reviewer" className="sm:col-span-2"><textarea className="input" value={d.notes} onChange={(e) => set({ notes: e.target.value })} /></Field>
        </div>
      </div>
    </div>
  );
}

function Preview({ d }: { d: Draft }) {
  const c = d.clientMode === "existing" ? d.client && `${d.client.name} (${d.client.reference})` : `${d.newClient.name} (${d.newClient.reference}) — new client`;
  return (
    <div>
      <h3 className="mb-3 font-medium">Proposed allocation</h3>
      <div className="grid gap-x-8 md:grid-cols-2">
        <dl><KV label="Client" value={c} /><KV label="Service" value={human(d.service_type) + (d.service_reference ? ` · ${d.service_reference}` : "")} /><KV label="Bandwidth" value={d.bandwidth_mbps && `${d.bandwidth_mbps} Mbps`} /><KV label="Description" value={d.description} /></dl>
        <dl><KV label="Site" value={d.site && `${d.site.code} — ${d.site.name}`} /><KV label="Equipment" value={d.equipment?.name} /><KV label="Interface" value={d.iface?.name} mono />
          <KV label="VLAN" value={d.vlan ? `${d.vlan.vlan_id} in ${d.scope?.name}` : "none"} mono /><KV label="IP" value={d.ip_address} mono /></dl>
      </div>
    </div>
  );
}
