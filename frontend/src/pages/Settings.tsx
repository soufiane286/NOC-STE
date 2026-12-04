import { useRef, useState } from "react";
import { DownloadCloud, Pencil, Plus, Trash2, UploadCloud } from "lucide-react";
import { useAuth } from "../lib/auth";
import { api, ApiError, download } from "../lib/api";
import { useApi } from "../lib/hooks";
import type { EquipmentType } from "../lib/types";
import { RequirePerm, useCrumbs } from "../components/Layout";
import { Confirm, Field, Loading, Modal, PageHeader, Spinner, Tabs, TypeChip, useToast } from "../components/ui";
import { fieldErrors } from "../components/shared";

export default function SettingsPage() {
  useCrumbs([{ label: "Settings" }]);
  const [tab, setTab] = useState<"types" | "backup">("types");
  return (
    <RequirePerm perm="settings.manage">
      <PageHeader title="Settings" subtitle="Reference data used across the inventory." />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "types", label: "Equipment categories" }, { id: "backup", label: "Backup & restore" }]} />
      {tab === "types" ? <Types /> : <BackupRestore />}
    </RequirePerm>
  );
}

function Types() {
  const { data, reload } = useApi<EquipmentType[]>("/api/equipment-types");
  const [edit, setEdit] = useState<EquipmentType | "new" | null>(null);
  const [del, setDel] = useState<EquipmentType | null>(null);
  const toast = useToast();
  if (!data) return <Loading />;
  const remove = async () => {
    try { await api.del(`/api/equipment-types/${del!.id}`); toast("ok", "Category deleted."); reload(); }
    catch (e) { toast("err", (e as ApiError).message); } finally { setDel(null); }
  };
  return (
    <div className="card">
      <div className="flex justify-end border-b border-line p-3"><button className="btn-primary" onClick={() => setEdit("new")}><Plus className="h-4 w-4" />New category</button></div>
      <table className="w-full">
        <thead className="border-b border-line"><tr><th className="th">Code</th><th className="th">Name</th><th className="th">Domain</th><th className="th">Description</th><th className="th" /></tr></thead>
        <tbody className="divide-y divide-line/70">
          {data.map((t) => (
            <tr key={t.id}>
              <td className="td"><TypeChip code={t.code} color={t.color} /></td>
              <td className="td">{t.name}{t.is_system && <span className="ml-2 text-[10px] text-muted">built-in</span>}</td>
              <td className="td text-muted">{t.domain}</td>
              <td className="td text-muted">{t.description}</td>
              <td className="td text-right whitespace-nowrap">
                <button className="btn-ghost p-1.5" onClick={() => setEdit(t)}><Pencil className="h-4 w-4" /></button>
                {!t.is_system && <button className="btn-ghost p-1.5 text-red-400" onClick={() => setDel(t)}><Trash2 className="h-4 w-4" /></button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <Editor open={!!edit} onClose={() => setEdit(null)} onSaved={reload}
        title={edit === "new" ? "New equipment category" : `Edit ${edit?.name ?? ""}`}
        url={edit && edit !== "new" ? `/api/equipment-types/${edit.id}` : "/api/equipment-types"} method={edit === "new" ? "post" : "put"}
        initial={edit && edit !== "new"
          ? { code: edit.code, name: edit.name, domain: edit.domain, description: edit.description ?? "", color: edit.color ?? "#64748b" }
          : { code: "", name: "", domain: "TELECOM", description: "", color: "#64748b" }}
        lockCode={!!edit && edit !== "new" && edit.is_system} />
      <Confirm open={!!del} onClose={() => setDel(null)} onConfirm={remove} title={`Delete ${del?.name}?`} message="Categories still used by equipment cannot be deleted." />
    </div>
  );
}

function Editor({ open, onClose, onSaved, title, url, method, initial, lockCode }: {
  open: boolean; onClose: () => void; onSaved: () => void; title: string; url: string; method: "post" | "put";
  initial: Record<string, string>; lockCode: boolean;
}) {
  const [v, setV] = useState(initial);
  const [was, setWas] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  if (open !== was) { setWas(open); if (open) { setV(initial); setErrors({}); } }
  const save = async () => {
    setBusy(true);
    try { await api[method](url, v); toast("ok", "Saved."); onSaved(); onClose(); }
    catch (e) { setErrors(fieldErrors(e)); toast("err", (e as ApiError).message); }
    finally { setBusy(false); }
  };
  return (
    <Modal open={open} onClose={onClose} title={title}
      footer={<><button className="btn-secondary" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy} onClick={save}>{busy && <Spinner className="h-4 w-4 text-white" />}Save</button></>}>
      <div className="grid gap-3.5 sm:grid-cols-2">
        <Field label="Code *" error={errors.code}><input className="input mono uppercase" disabled={lockCode} value={v.code} onChange={(e) => setV({ ...v, code: e.target.value })} /></Field>
        <Field label="Name *" error={errors.name}><input className="input" value={v.name} onChange={(e) => setV({ ...v, name: e.target.value })} /></Field>
        <Field label="Domain *" error={errors.domain}>
          <select className="input" value={v.domain} onChange={(e) => setV({ ...v, domain: e.target.value })}><option value="TELECOM">Telecom</option><option value="IT">IT</option></select>
        </Field>
        <Field label="Colour" error={errors.color} hint="Used to mark this category in lists, maps and topology.">
          <div className="flex gap-2"><input type="color" className="h-9 w-12 rounded border border-line bg-panel2" value={v.color} onChange={(e) => setV({ ...v, color: e.target.value })} />
            <input className="input mono" value={v.color} onChange={(e) => setV({ ...v, color: e.target.value })} /></div>
        </Field>
        <Field label="Description" error={errors.description} className="sm:col-span-2"><input className="input" value={v.description} onChange={(e) => setV({ ...v, description: e.target.value })} /></Field>
      </div>
    </Modal>
  );
}

interface Manifest { app: string; created_at: string; schema_revision: string; tables: Record<string, number>; documents: number; compatible?: boolean }

function BackupRestore() {
  const { logout } = useAuth();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [manifest, setManifest] = useState<Manifest | null>(null);
  const [confirm, setConfirm] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  const doBackup = async () => {
    setBusy(true);
    try { await download("/api/system/backup", `noc-ste-backup-${new Date().toISOString().slice(0, 16).replace(/[:T]/g, "")}.noc-ste`); toast("ok", "Backup downloaded."); }
    catch { toast("err", "Backup failed."); } finally { setBusy(false); }
  };
  const pick = async (f: File) => {
    setFile(f); setManifest(null); setConfirm("");
    const fd = new FormData(); fd.append("file", f);
    try { setManifest(await api.post<Manifest>("/api/system/backup/inspect", fd)); }
    catch (e) { const ae = e as ApiError; toast("err", ae.fields.file ?? ae.message); setFile(null); }
  };
  const doRestore = async () => {
    if (!file) return;
    const fd = new FormData(); fd.append("file", file); fd.append("confirm", confirm);
    setBusy(true);
    try {
      await api.post("/api/system/restore", fd);
      toast("ok", "Restore complete. Please sign in again.");
      setTimeout(() => logout(), 1200);
    } catch (e) { toast("err", (e as ApiError).message); } finally { setBusy(false); }
  };
  const rows = manifest ? Object.values(manifest.tables).reduce((a, b) => a + b, 0) : 0;

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <section className="card p-5">
        <div className="mb-3 flex items-center gap-3"><span className="icon-chip bg-brand text-white shadow-glow"><DownloadCloud className="h-5 w-5" /></span>
          <div><h2 className="font-bold">Export everything</h2><p className="text-sm text-muted">One <span className="mono">.noc-ste</span> file with all data, settings, users and documents.</p></div></div>
        <ul className="mb-4 list-inside list-disc space-y-1 text-sm text-muted">
          <li>Infrastructure, network resources, clients, reservations, incidents, imports and audit log</li>
          <li>Equipment categories, manufacturers and every user account (passwords stay hashed)</li>
          <li>Attached documents</li>
        </ul>
        <button className="btn-primary" disabled={busy} onClick={doBackup}>{busy && <Spinner className="h-4 w-4 text-white" />}<DownloadCloud className="h-4 w-4" />Download full backup</button>
        <p className="mt-3 text-xs text-muted">Keep this file somewhere safe: it contains all operational data. From the server you can also run <span className="mono">sudo ./noc-ste.sh backup</span>.</p>
      </section>
      <section className="card p-5">
        <div className="mb-3 flex items-center gap-3"><span className="icon-chip bg-gradient-to-br from-amber-400 to-red-500 text-white"><UploadCloud className="h-5 w-5" /></span>
          <div><h2 className="font-bold">Restore from a backup</h2><p className="text-sm text-muted">Replaces <b>all</b> current data with the content of the file.</p></div></div>
        <input ref={fileRef} type="file" accept=".noc-ste,.zip" hidden onChange={(e) => e.target.files?.[0] && pick(e.target.files[0])} />
        <button className="btn-secondary mb-3" onClick={() => fileRef.current?.click()}>{file ? file.name : "Choose backup file…"}</button>
        {manifest && (
          <div className="mb-3 rounded-lg border border-line/70 bg-panel2/50 p-3 text-sm">
            <div>Created <b>{new Date(manifest.created_at).toLocaleString()}</b></div>
            <div className="text-muted">{rows} records · {manifest.documents} documents · {manifest.tables.users ?? 0} users · {manifest.tables.equipment ?? 0} equipment</div>
            {!manifest.compatible && <div className="mt-2 text-red-400">This backup comes from a different version of NOC-STE and cannot be restored here.</div>}
          </div>
        )}
        {manifest?.compatible && (<>
          <Field label="Type RESTORE to confirm" hint="Everyone, including you, will be signed out. Accounts and passwords become those stored in the backup.">
            <input className="input mono" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
          </Field>
          <button className="btn-danger mt-3" disabled={busy || confirm !== "RESTORE"} onClick={doRestore}>{busy && <Spinner className="h-4 w-4 text-white" />}Restore now</button>
        </>)}
      </section>
    </div>
  );
}
