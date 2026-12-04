import { useState, type FormEvent } from "react";
import { ShieldCheck } from "lucide-react";
import { useAuth } from "../lib/auth";
import { api, ApiError } from "../lib/api";
import type { User } from "../lib/types";
import { Field, Modal, Spinner, useToast } from "../components/ui";
import { BrandMark, ThemePicker } from "../components/Layout";

export default function Login() {
  const { login } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await login(username, password);
    } catch (err) {
      setError((err as ApiError).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-full">
      <div className="relative hidden flex-1 overflow-hidden bg-brand lg:block">
        <NetworkArt />
        <div className="relative flex h-full flex-col justify-between p-12 text-white">
          <div className="flex items-center gap-3"><BrandMark className="h-11 w-11 bg-white/15 shadow-none ring-1 ring-white/30" /><span className="text-xl font-extrabold tracking-tight">NOC-STE</span></div>
          <div>
            <h1 className="max-w-lg text-[44px] font-extrabold leading-[1.05] tracking-tight">See your whole network.<br />Operate it with confidence.</h1>
            <p className="mt-4 max-w-md text-[15px] text-white/80">Inventory, topology, IP & VLAN resources and client access — with approvals that keep every allocation conflict-free.</p>
            <div className="mt-8 flex flex-wrap gap-2">
              {["Live NOC dashboard", "Interactive topology", "Conflict-free reservations", "Approval workflow"].map((x) => (
                <span key={x} className="rounded-full border border-white/25 bg-white/10 px-3 py-1 text-xs font-semibold backdrop-blur">{x}</span>))}
            </div>
          </div>
          <div className="text-xs text-white/60">NOC-STE · Telecom & IT Asset Manager</div>
        </div>
      </div>
      <div className="relative flex w-full items-center justify-center p-6 lg:w-[520px]">
        <div className="absolute right-4 top-4"><ThemePicker /></div>
        <form onSubmit={submit} className="w-full max-w-sm">
          <div className="mb-8 lg:hidden"><BrandMark className="h-11 w-11" /></div>
          <h2 className="text-[28px] font-extrabold tracking-tight">Welcome back</h2>
          <p className="mb-7 mt-1 text-sm text-muted">Sign in to NOC-STE.</p>
          <div className="space-y-4">
            <Field label="Username">
              <input className="input py-2.5" autoFocus autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} />
            </Field>
            <Field label="Password">
              <input className="input py-2.5" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </Field>
            {error && <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-sm text-red-400">{error}</div>}
            <button className="btn-primary w-full py-2.5 text-[15px]" disabled={busy || !username || !password}>
              {busy && <Spinner className="h-4 w-4 text-white" />} Sign in
            </button>
          </div>
          <p className="mt-6 text-xs text-muted">Forgot your password? Ask the Administrator for a temporary one.</p>
        </form>
      </div>
    </div>
  );
}

function NetworkArt() {
  const nodes = [[120, 140], [320, 90], [520, 180], [220, 320], [440, 360], [640, 300], [120, 520], [360, 560], [600, 520], [740, 120], [760, 460]];
  const links = [[0, 1], [1, 2], [0, 3], [3, 4], [2, 4], [2, 5], [4, 5], [3, 6], [6, 7], [4, 7], [7, 8], [5, 8], [2, 9], [5, 10], [8, 10], [1, 9]];
  return (
    <svg className="absolute inset-0 h-full w-full opacity-40" viewBox="0 0 860 700" preserveAspectRatio="xMidYMid slice">
      {links.map(([a, b], i) => <line key={i} x1={nodes[a][0]} y1={nodes[a][1]} x2={nodes[b][0]} y2={nodes[b][1]} stroke="white" strokeOpacity="0.5" strokeWidth="1.5" />)}
      {nodes.map(([x, y], i) => <g key={i}><circle cx={x} cy={y} r={i % 3 === 0 ? 16 : 10} fill="white" fillOpacity="0.15" /><circle cx={x} cy={y} r={i % 3 === 0 ? 6 : 4} fill="white" /></g>)}
    </svg>
  );
}

function PasswordForm({ onDone, submitLabel }: { onDone: () => void; submitLabel: string }) {
  const { setMe } = useAuth();
  const [cur, setCur] = useState("");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (pw !== pw2) return setErrors({ new_password2: "Passwords do not match." });
    setBusy(true);
    setErrors({});
    try {
      setMe(await api.post<{ user: User; permissions: string[] }>("/api/auth/change-password", { current_password: cur, new_password: pw }));
      toast("ok", "Password changed. Other sessions were signed out.");
      onDone();
    } catch (err) {
      const ae = err as ApiError;
      setErrors(Object.keys(ae.fields).length ? ae.fields : { new_password: ae.message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-3.5">
      <Field label="Current password" error={errors.current_password}>
        <input className="input" type="password" autoComplete="current-password" value={cur} onChange={(e) => setCur(e.target.value)} />
      </Field>
      <Field label="New password" error={errors.new_password} hint="At least 10 characters, mixing letters with digits or symbols.">
        <input className="input" type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} />
      </Field>
      <Field label="Confirm new password" error={errors.new_password2}>
        <input className="input" type="password" autoComplete="new-password" value={pw2} onChange={(e) => setPw2(e.target.value)} />
      </Field>
      <button className="btn-primary w-full" disabled={busy || !cur || !pw}>
        {busy && <Spinner className="h-4 w-4 text-white" />} {submitLabel}
      </button>
    </form>
  );
}

export function ForcedPasswordChange() {
  const { logout, user } = useAuth();
  return (
    <div className="flex min-h-full items-center justify-center p-6">
      <div className="card w-full max-w-sm p-7 shadow-2xl"><div className="mb-5"><BrandMark /></div>
        <div className="mb-5 flex items-center gap-3">
          <ShieldCheck className="h-8 w-8 text-accent" />
          <div>
            <div className="font-semibold">Set a new password</div>
            <div className="text-xs text-muted">Required before {user?.username} can continue.</div>
          </div>
        </div>
        <PasswordForm onDone={() => {}} submitLabel="Save and continue" />
        <button className="btn-ghost mt-3 w-full" onClick={logout}>Sign out</button>
      </div>
    </div>
  );
}

export function ChangePasswordModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Modal open={open} onClose={onClose} title="Change password">
      <PasswordForm onDone={onClose} submitLabel="Change password" />
    </Modal>
  );
}
