import { useEffect, useState, type ReactNode } from "react";
import { api, ApiError } from "../lib/api";
import { cx, Field, human, Modal, Spinner, useToast } from "./ui";
import { fieldErrors } from "./shared";

export type Opt = string | [string | number, string];
export interface FieldDef {
  k: string;
  label: string;
  type?: "text" | "number" | "select" | "textarea" | "date" | "datetime" | "checkbox" | "mono" | "multiselect";
  options?: Opt[];
  hint?: string;
  span?: boolean;
  required?: boolean;
  placeholder?: string;
  show?: (v: Record<string, unknown>) => boolean;
  disabled?: boolean;
}

/** Generic create/edit form bound to an API endpoint. Empty strings are sent as null. */
export function FormModal<T = unknown>({ open, onClose, title, url, method = "post", initial, fields, onSaved, wide, transform, intro, submitLabel, onValues }: {
  open: boolean; onClose: () => void; title: string; url: string; method?: "post" | "put" | "patch";
  initial: Record<string, unknown>; fields: FieldDef[]; onSaved: (r: T) => void; wide?: boolean;
  transform?: (v: Record<string, unknown>) => Record<string, unknown>; intro?: ReactNode; submitLabel?: string;
  onValues?: (v: Record<string, unknown>) => void;
}) {
  const [v, setV] = useState<Record<string, unknown>>(initial);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  // reset only when the dialog opens
  useEffect(() => { if (open) { setV(initial); setErrors({}); } }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { if (open) onValues?.(v); }, [v, open]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = async () => {
    setBusy(true);
    setErrors({});
    let body: Record<string, unknown> = Object.fromEntries(Object.entries(v).map(([k, x]) => [k, x === "" ? null : x]));
    if (transform) body = transform(body);
    try {
      const r = await api[method]<T>(url, body);
      toast("ok", "Saved.");
      onSaved(r);
      onClose();
    } catch (e) {
      setErrors(fieldErrors(e));
      toast("err", (e as ApiError).message);
    } finally { setBusy(false); }
  };

  return (
    <Modal open={open} onClose={onClose} title={title} wide={wide}
      footer={<><button className="btn-secondary" onClick={onClose}>Cancel</button>
        <button className="btn-primary" disabled={busy} onClick={save}>{busy && <Spinner className="h-4 w-4 text-white" />}{submitLabel ?? "Save"}</button></>}>
      {intro && <div className="mb-4 text-sm text-muted">{intro}</div>}
      <div className={cx("grid gap-3.5", wide && "sm:grid-cols-2")}>
        {fields.filter((f) => !f.show || f.show(v)).map((f) => (
          <Field key={f.k} label={f.label + (f.required ? " *" : "")} error={errors[f.k]} hint={f.hint} className={cx(f.span && "sm:col-span-2")}>
            <Input f={f} value={v[f.k]} onChange={(x) => setV((cur) => ({ ...cur, [f.k]: x }))} />
          </Field>
        ))}
      </div>
    </Modal>
  );
}

export function Input({ f, value, onChange }: { f: FieldDef; value: unknown; onChange: (v: unknown) => void }) {
  const s = value === null || value === undefined ? "" : String(value);
  switch (f.type) {
    case "select":
      return (
        <select className="input" value={s} disabled={f.disabled} onChange={(e) => onChange(e.target.value)}>
          <option value="">{f.required ? "Select…" : "—"}</option>
          {f.options?.map((o) => Array.isArray(o)
            ? <option key={String(o[0])} value={String(o[0])}>{o[1]}</option>
            : <option key={o} value={o}>{human(o)}</option>)}
        </select>
      );
    case "multiselect": {
      const cur = new Set((Array.isArray(value) ? value : []).map(String));
      return (
        <div className="max-h-40 overflow-y-auto rounded-md border border-line bg-panel2 p-2">
          {f.options?.map((o) => {
            const [id, label] = Array.isArray(o) ? [String(o[0]), o[1]] : [o, human(o)];
            return (
              <label key={id} className="flex items-center gap-2 py-0.5 text-sm">
                <input type="checkbox" checked={cur.has(id)} onChange={(e) => {
                  const n = new Set(cur); if (e.target.checked) n.add(id); else n.delete(id);
                  onChange([...n].map(Number));
                }} />{label}
              </label>
            );
          })}
        </div>
      );
    }
    case "textarea":
      return <textarea className="input min-h-[80px]" value={s} onChange={(e) => onChange(e.target.value)} placeholder={f.placeholder} />;
    case "checkbox":
      return <label className="flex items-center gap-2 pt-1 text-sm"><input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} />{f.placeholder ?? "Yes"}</label>;
    case "date":
      return <input className="input" type="date" value={s.slice(0, 10)} onChange={(e) => onChange(e.target.value)} />;
    case "datetime":
      return <input className="input" type="datetime-local" value={s.slice(0, 16)} onChange={(e) => onChange(e.target.value)} />;
    case "number":
      return <input className="input mono" inputMode="numeric" value={s} placeholder={f.placeholder} onChange={(e) => onChange(e.target.value)} />;
    default:
      return <input className={cx("input", f.type === "mono" && "mono")} value={s} disabled={f.disabled} placeholder={f.placeholder} onChange={(e) => onChange(e.target.value)} />;
  }
}
