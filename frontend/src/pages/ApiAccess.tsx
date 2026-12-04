import { useState } from "react";
import { Bot, Check, Copy, KeyRound, Plus, ShieldCheck, Trash2 } from "lucide-react";
import { api, ApiError } from "../lib/api";
import { useApi } from "../lib/hooks";
import { useAuth } from "../lib/auth";
import { useCrumbs } from "../components/Layout";
import { Confirm, cx, Empty, Field, fmtDate, Loading, Modal, PageHeader, Pill, Spinner, Tabs, useToast } from "../components/ui";

interface Token { id: number; name: string; prefix: string; read_only: boolean; created_at: string; expires_at: string | null; last_used_at: string | null; user: { id: number; username: string } }

const TOOLS_RO = ["search", "get_dashboard", "list_sites / get_site", "list_equipment / get_equipment", "list_interfaces", "find_free_ports",
  "list_connections", "list_vlan_scopes / list_available_vlans", "list_subnets / next_free_ips", "list_clients / get_client / trace_client",
  "list_reservations / get_reservation", "list_incidents", "list_vendors / get_vendor", "run_report"];
const TOOLS_RW = ["submit_client_access (goes to approval)", "create_incident / add_incident_comment", "set_equipment_status (Administrator)"];

function CopyBlock({ text, label }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); } catch {
      const t = document.createElement("textarea"); t.value = text; document.body.appendChild(t); t.select(); document.execCommand("copy"); t.remove();
    }
    setDone(true); setTimeout(() => setDone(false), 1500);
  };
  return (
    <div className="relative">
      {label && <div className="mb-1 text-xs font-semibold text-muted">{label}</div>}
      <pre className="overflow-x-auto rounded-lg border border-line/70 bg-bg/70 p-3 pr-12 font-mono text-[12px] leading-relaxed">{text}</pre>
      <button onClick={copy} className="btn-ghost absolute right-1.5 top-6 p-1.5" title="Copy">{done ? <Check className="h-4 w-4 text-emerald-500" /> : <Copy className="h-4 w-4" />}</button>
    </div>
  );
}

export default function ApiAccessPage() {
  useCrumbs([{ label: "API & MCP access" }]);
  const { can } = useAuth();
  const [all, setAll] = useState(false);
  const { data, loading, reload } = useApi<Token[]>(`/api/auth/tokens${all ? "?all=1" : ""}`);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [readOnly, setReadOnly] = useState(true);
  const [days, setDays] = useState("90");
  const [busy, setBusy] = useState(false);
  const [created, setCreated] = useState<string | null>(null);
  const [revoke, setRevoke] = useState<Token | null>(null);
  const [client, setClient] = useState<"code" | "desktop" | "json" | "test">("code");
  const toast = useToast();
  const base = window.location.origin;
  const url = `${base}/mcp`;
  const tok = created ?? "nst_YOUR_TOKEN";

  const create = async () => {
    setBusy(true);
    try {
      const r = await api.post<Token & { token: string }>("/api/auth/tokens", { name, read_only: readOnly, expires_in_days: days || null });
      setCreated(r.token); setCreating(false); setName(""); reload();
    } catch (e) { const ae = e as ApiError; toast("err", Object.values(ae.fields)[0] ?? ae.message); }
    finally { setBusy(false); }
  };
  const doRevoke = async () => {
    try { await api.del(`/api/auth/tokens/${revoke!.id}`); toast("ok", "Token revoked."); reload(); }
    catch (e) { toast("err", (e as ApiError).message); } finally { setRevoke(null); }
  };

  const snippets = {
    code: `claude mcp add --transport http noc-ste ${url} \\\n  --header "Authorization: Bearer ${tok}"`,
    desktop: JSON.stringify({ mcpServers: { "noc-ste": { command: "npx", args: ["-y", "mcp-remote", url, "--header", "Authorization:${AUTH_HEADER}"],
      env: { AUTH_HEADER: `Bearer ${tok}` } } } }, null, 2),
    json: JSON.stringify({ mcpServers: { "noc-ste": { type: "http", url, headers: { Authorization: `Bearer ${tok}` } } } }, null, 2),
    test: `curl -s ${url} -H "Authorization: Bearer ${tok}" -H "Content-Type: application/json" \\\n  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_dashboard","arguments":{}}}'`,
  };

  return (
    <>
      <PageHeader title="API & MCP access" subtitle="Let AI assistants (Claude and other MCP clients) and scripts work with NOC-STE on your behalf, with your permissions."
        actions={<button className="btn-primary" onClick={() => setCreating(true)}><Plus className="h-4 w-4" />New token</button>} />

      {created && (
        <div className="mb-5 rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-4">
          <div className="mb-2 flex items-center gap-2 font-bold"><ShieldCheck className="h-5 w-5 text-emerald-500" />Copy your token now — it won't be shown again</div>
          <CopyBlock text={created} />
          <div className="mt-2 text-xs text-muted">The setup snippets below now contain this token.</div>
        </div>
      )}

      <div className="grid gap-4 xl:grid-cols-5">
        <section className="card p-5 xl:col-span-3">
          <div className="mb-3 flex items-center gap-3"><span className="icon-chip bg-brand text-white shadow-glow"><Bot className="h-5 w-5" /></span>
            <div><h2 className="font-bold">Connect an MCP client</h2><div className="text-sm text-muted">Server address: <span className="mono text-fg">{url}</span> · transport: Streamable HTTP · auth: Bearer token</div></div></div>
          <Tabs value={client} onChange={setClient} tabs={[{ id: "code", label: "Claude Code" }, { id: "desktop", label: "Claude Desktop" }, { id: "json", label: "Other clients" }, { id: "test", label: "Test with curl" }]} />
          {client === "code" && <CopyBlock label="Run in a terminal" text={snippets.code} />}
          {client === "desktop" && <><CopyBlock label="Add to claude_desktop_config.json (Settings → Developer → Edit config), then restart Claude Desktop. Needs Node.js." text={snippets.desktop} /></>}
          {client === "json" && <CopyBlock label="For clients that accept an HTTP MCP server with custom headers" text={snippets.json} />}
          {client === "test" && <CopyBlock label="Quick check from any machine that can reach NOC-STE" text={snippets.test} />}
          <p className="mt-3 text-xs text-muted">Use HTTPS when NOC-STE is reached over an untrusted network — the token travels in a header. Requests from web pages on other sites are refused.</p>
        </section>
        <section className="card p-5 xl:col-span-2">
          <h2 className="mb-2 font-bold">What the assistant can do</h2>
          <p className="mb-3 text-sm text-muted">Exactly what your role allows — nothing more. Account, user, backup and import administration are never available through tokens.</p>
          <div className="mb-1 text-xs font-bold uppercase tracking-wider text-muted">Read tools</div>
          <div className="mb-3 flex flex-wrap gap-1">{TOOLS_RO.map((t) => <span key={t} className="rounded bg-panel2 px-1.5 py-0.5 font-mono text-[11px]">{t}</span>)}</div>
          <div className="mb-1 text-xs font-bold uppercase tracking-wider text-muted">Write tools (read-write tokens only)</div>
          <div className="flex flex-wrap gap-1">{TOOLS_RW.map((t) => <span key={t} className="rounded bg-amber-500/10 px-1.5 py-0.5 font-mono text-[11px] text-amber-500">{t}</span>)}</div>
        </section>
      </div>

      <div className="mb-2 mt-6 flex items-center justify-between">
        <h2 className="text-[15px] font-bold">Your tokens</h2>
        {can("users.manage") && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />Show every user's tokens</label>}
      </div>
      <div className="card">
        {loading && !data ? <Loading /> : !data?.length ? <Empty title="No active tokens" hint="Create one to connect an assistant or script." /> : (
          <table className="w-full"><thead className="border-b border-line"><tr>
            <th className="th">Name</th>{all && <th className="th">User</th>}<th className="th">Token</th><th className="th">Access</th><th className="th">Created</th><th className="th">Last used</th><th className="th">Expires</th><th className="th" /></tr></thead>
            <tbody className="divide-y divide-line/70">{data.map((t) => (
              <tr key={t.id}>
                <td className="td font-medium"><KeyRound className="mr-1.5 inline h-3.5 w-3.5 text-muted" />{t.name}</td>{all && <td className="td">{t.user.username}</td>}
                <td className="td mono text-muted">{t.prefix}…</td>
                <td className="td"><Pill value={t.read_only ? "READ ONLY" : "READ WRITE"} tone={t.read_only ? "blue" : "amber"} /></td>
                <td className="td text-xs text-muted">{fmtDate(t.created_at)}</td><td className="td text-xs text-muted">{t.last_used_at ? fmtDate(t.last_used_at) : "never"}</td>
                <td className="td text-xs text-muted">{t.expires_at ? fmtDate(t.expires_at, false) : "never"}</td>
                <td className="td text-right"><button className="btn-ghost px-2 py-1 text-xs text-red-400" onClick={() => setRevoke(t)}><Trash2 className="h-3.5 w-3.5" />Revoke</button></td>
              </tr>))}</tbody></table>
        )}
      </div>

      <Modal open={creating} onClose={() => setCreating(false)} title="New API / MCP token"
        footer={<><button className="btn-secondary" onClick={() => setCreating(false)}>Cancel</button>
          <button className="btn-primary" disabled={busy || !name.trim()} onClick={create}>{busy && <Spinner className="h-4 w-4 text-white" />}Create token</button></>}>
        <div className="space-y-4">
          <Field label="Name" hint="Where it will be used, e.g. “Claude Desktop – my laptop”."><input className="input" autoFocus value={name} onChange={(e) => setName(e.target.value)} /></Field>
          <div>
            <div className="label">Access</div>
            <div className="grid grid-cols-2 gap-2">
              {[[true, "Read only", "Look up, search, trace, report. Recommended."], [false, "Read & write", "Also submit requests, open incidents, report status."]].map(([ro, t, d]) => (
                <button key={String(ro)} onClick={() => setReadOnly(ro as boolean)} className={cx("rounded-lg border p-3 text-left", readOnly === ro ? "border-accent bg-accent/10" : "border-line hover:border-accent/40")}>
                  <div className="text-sm font-semibold">{t as string}</div><div className="text-xs text-muted">{d as string}</div></button>))}
            </div>
          </div>
          <Field label="Expires after (days)" hint="Empty = never. Shorter is safer."><input className="input mono w-32" value={days} onChange={(e) => setDays(e.target.value.replace(/\D/g, ""))} /></Field>
        </div>
      </Modal>
      <Confirm open={!!revoke} onClose={() => setRevoke(null)} onConfirm={doRevoke} title={`Revoke “${revoke?.name}”?`} message="Clients using this token lose access immediately." confirmLabel="Revoke" />
    </>
  );
}
