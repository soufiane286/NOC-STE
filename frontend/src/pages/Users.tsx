import { useState } from "react";
import { KeyRound, Lock, Pencil, Plus, ShieldCheck } from "lucide-react";
import { api, ApiError, qs } from "../lib/api";
import { useApi, useDebounced } from "../lib/hooks";
import type { AuditEntry, Page, User } from "../lib/types";
import { RequirePerm, useCrumbs } from "../components/Layout";
import { Confirm, cx, Empty, ErrorBox, Field, fmtDate, Loading, Modal, PageHeader, Pagination, Spinner, Tabs, useToast } from "../components/ui";
import { ActivityRow, fieldErrors } from "../components/shared";
import { RowBox, SelectAllBox, SelectionBar, useBulk, useSelection } from "../components/Bulk";

const ROLE_LABEL = { ADMIN: "Administrator", MANAGER: "Manager", USER: "User" } as const;

export default function UsersPage() {
  useCrumbs([{ label: "User Management" }]);
  const [tab, setTab] = useState<"users" | "audit">("users");
  return (
    <RequirePerm perm="users.manage">
      <PageHeader title="User Management" subtitle="Accounts, roles and the complete audit log." />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "users", label: "Users" }, { id: "audit", label: "Audit log" }]} />
      {tab === "users" ? <UsersTab /> : <AuditTab />}
    </RequirePerm>
  );
}

function UsersTab() {
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [page, setPage] = useState(1);
  const { data, error, loading, reload } = useApi<Page<User>>(`/api/users${qs({ q: dq, page })}`);
  const sel = useSelection((data?.items ?? []).filter((u) => !u.is_primary_admin).map((u) => u.id));
  const bulk = useBulk("users", () => { sel.clear(); reload(); });
  const [form, setForm] = useState<{ open: boolean; user?: User }>({ open: false });
  const [resetFor, setResetFor] = useState<User | null>(null);
  const [temp, setTemp] = useState<{ user: string; pw: string } | null>(null);
  const toast = useToast();

  const doReset = async () => {
    if (!resetFor) return;
    try {
      const r = await api.post<{ temporary_password: string }>(`/api/users/${resetFor.id}/reset-password`);
      setTemp({ user: resetFor.username, pw: r.temporary_password });
      reload();
    } catch (e) { toast("err", (e as ApiError).message); }
    finally { setResetFor(null); }
  };
  const unlock = async (u: User) => {
    try { await api.post(`/api/users/${u.id}/unlock`); toast("ok", `${u.username} unlocked.`); reload(); }
    catch (e) { toast("err", (e as ApiError).message); }
  };

  return (
    <div className="card">
      <div className="flex justify-between gap-2 border-b border-line p-3">
        <input className="input max-w-xs" placeholder="Search users…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
        <button className="btn-primary" onClick={() => setForm({ open: true })}><Plus className="h-4 w-4" />New user</button>
      </div>
      <SelectionBar s={sel} total={data?.total} pageCount={data?.items.length ?? 0} busy={bulk.busy}>
        <button className="btn-secondary py-1 text-xs" onClick={() => bulk.run("activate", [...sel.selected], {}, "Activated")}>Activate</button>
        <button className="btn-secondary py-1 text-xs text-red-400" onClick={() => bulk.run("deactivate", [...sel.selected], {}, "Disabled")}>Disable</button>
      </SelectionBar>
      {error ? <div className="p-4"><ErrorBox error={error} onRetry={reload} /></div> : loading && !data ? <Loading /> : !data?.items.length ? <Empty title="No users" /> : (
        <table className="w-full">
          <thead className="border-b border-line"><tr><th className="th w-8"><SelectAllBox s={sel} /></th><th className="th">User</th><th className="th">Role</th><th className="th">Status</th><th className="th">Last login</th><th className="th" /></tr></thead>
          <tbody className="divide-y divide-line/70">
            {data.items.map((u) => (
              <tr key={u.id} className={cx(sel.has(u.id) && "bg-accent/10")}>
                <td className="td">{!u.is_primary_admin && <RowBox s={sel} id={u.id} />}</td>
                <td className="td"><div className="font-medium">{u.full_name}</div><div className="mono text-muted">{u.username}{u.email && ` · ${u.email}`}</div></td>
                <td className="td">
                  <span className={cx("inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs",
                    u.role === "ADMIN" ? "bg-accent/15 text-accent" : u.role === "MANAGER" ? "bg-violet-500/15 text-violet-400" : "bg-panel2 text-muted")}>
                    {u.is_primary_admin && <ShieldCheck className="h-3 w-3" />}{u.is_emergency ? "Emergency Administrator" : ROLE_LABEL[u.role]}
                  </span>
                </td>
                <td className="td text-xs">
                  {!u.is_active ? <span className="text-red-400">Disabled</span> : u.locked ? <span className="text-amber-500">Locked</span> : <span className="text-emerald-500">Active</span>}
                  {u.must_change_password && <span className="ml-2 text-muted">· must change password</span>}
                </td>
                <td className="td text-muted">{fmtDate(u.last_login_at)}</td>
                <td className="td text-right whitespace-nowrap">
                  {u.is_emergency && <span className="mr-2 text-xs text-amber-500" title="Created from the server (break-glass)">expires {fmtDate(u.emergency_expires_at ?? null)}</span>}
                  {u.is_emergency && u.is_active && <button className="btn-ghost px-2 py-1 text-xs text-red-400" onClick={() => bulk.run("deactivate", [u.id], {}, "Emergency access disabled")}>Disable</button>}
                  {!u.is_primary_admin && !u.is_emergency && <>
                    {u.locked && <button className="btn-ghost p-1.5" title="Unlock" onClick={() => unlock(u)}><Lock className="h-4 w-4" /></button>}
                    <button className="btn-ghost p-1.5" title="Reset password" onClick={() => setResetFor(u)}><KeyRound className="h-4 w-4" /></button>
                    <button className="btn-ghost p-1.5" title="Edit" onClick={() => setForm({ open: true, user: u })}><Pencil className="h-4 w-4" /></button>
                  </>}
                  {u.is_primary_admin && <span className="text-xs text-muted">Protected</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {data && <Pagination page={data.page} pages={data.pages} total={data.total} onPage={setPage} />}
      <UserForm open={form.open} user={form.user} onClose={() => setForm({ open: false })} onSaved={reload} />
      <Confirm open={!!resetFor} onClose={() => setResetFor(null)} onConfirm={doReset} danger={false} confirmLabel="Reset password"
        title={`Reset password for ${resetFor?.username}?`} message="A one-time temporary password is generated. The user's sessions are signed out and they must choose a new password at next sign-in." />
      <Modal open={!!temp} onClose={() => setTemp(null)} title="Temporary password" footer={<button className="btn-primary" onClick={() => setTemp(null)}>Done</button>}>
        <p className="mb-3 text-sm text-muted">Give this to <b className="text-fg">{temp?.user}</b> through a secure channel. It is shown only once.</p>
        <div className="mono select-all rounded-md border border-line bg-panel2 px-3 py-2.5 text-base">{temp?.pw}</div>
      </Modal>
    </div>
  );
}

function UserForm({ open, user, onClose, onSaved }: { open: boolean; user?: User; onClose: () => void; onSaved: () => void }) {
  const init = { username: user?.username ?? "", full_name: user?.full_name ?? "", email: user?.email ?? "", role: user?.role ?? "USER", password: "", is_active: user?.is_active ?? true };
  const [v, setV] = useState(init);
  const [was, setWas] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  if (open !== was) { setWas(open); if (open) { setV(init); setErrors({}); } }

  const save = async () => {
    setBusy(true);
    try {
      if (user) await api.patch(`/api/users/${user.id}`, { full_name: v.full_name, email: v.email || null, role: v.role, is_active: v.is_active });
      else await api.post("/api/users", { ...v, email: v.email || null });
      toast("ok", user ? "User updated." : "User created. They must change the password at first sign-in.");
      onSaved();
      onClose();
    } catch (e) {
      const f = fieldErrors(e);
      if (f.new_password) f.password = f.new_password;
      setErrors(f);
      toast("err", (e as ApiError).message);
    } finally { setBusy(false); }
  };

  return (
    <Modal open={open} onClose={onClose} title={user ? `Edit ${user.username}` : "New user"}
      footer={<><button className="btn-secondary" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy} onClick={save}>{busy && <Spinner className="h-4 w-4 text-white" />}Save</button></>}>
      <div className="space-y-3.5">
        <Field label="Username *" error={errors.username}><input className="input mono" disabled={!!user} value={v.username} onChange={(e) => setV({ ...v, username: e.target.value })} /></Field>
        <Field label="Full name *" error={errors.full_name}><input className="input" value={v.full_name} onChange={(e) => setV({ ...v, full_name: e.target.value })} /></Field>
        <Field label="E-mail" error={errors.email}><input className="input" value={v.email} onChange={(e) => setV({ ...v, email: e.target.value })} /></Field>
        <Field label="Role *" error={errors.role} hint="The Administrator role belongs to the primary account only.">
          <select className="input" value={v.role} onChange={(e) => setV({ ...v, role: e.target.value as User["role"] })}>
            <option value="USER">User — operational contributor</option>
            <option value="MANAGER">Manager — operational supervisor</option>
          </select>
        </Field>
        {!user && <Field label="Initial password *" error={errors.password} hint="At least 10 characters; the user must change it at first sign-in.">
          <input className="input" type="password" autoComplete="new-password" value={v.password} onChange={(e) => setV({ ...v, password: e.target.value })} />
        </Field>}
        {user && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={v.is_active} onChange={(e) => setV({ ...v, is_active: e.target.checked })} /> Account active</label>}
      </div>
    </Modal>
  );
}

function AuditTab() {
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [page, setPage] = useState(1);
  const { data, error, loading, reload } = useApi<Page<AuditEntry>>(`/api/activity${qs({ q: dq, page, per_page: 30 })}`);
  return (
    <div className="card">
      <div className="border-b border-line p-3"><input className="input max-w-xs" placeholder="Filter by user or record…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} /></div>
      {error ? <div className="p-4"><ErrorBox error={error} onRetry={reload} /></div> : loading && !data ? <Loading /> : !data?.items.length ? <Empty title="No entries" /> : (
        <ul className="divide-y divide-line">{data.items.map((a) => <ActivityRow key={a.id} a={a} showEntity />)}</ul>
      )}
      {data && <Pagination page={data.page} pages={data.pages} total={data.total} onPage={setPage} />}
    </div>
  );
}
