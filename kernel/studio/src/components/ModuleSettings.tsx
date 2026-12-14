import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Save } from "lucide-react";
import { api, type ModuleSettingSpec } from "../lib/api";
import { Field } from "./ui";
import { collect } from "../modules/registry";

/** Every module's own settings (declared by its engine part), plus sections its UI adds. */
export function ModuleSettings() {
  const sections = collect("settingsSections");
  const q = useQuery({ queryKey: ["module-settings"], queryFn: api.moduleSettings });
  const sys = useQuery({ queryKey: ["system"], queryFn: api.system });
  const titles = Object.fromEntries((sys.data?.factory?.modules ?? []).map((m) => [m.id, m.title]));
  return (
    <>
      {sections.map((S, i) => <S key={i} />)}
      {q.data && Object.entries(q.data.schemas).map(([id, schema]) => (
        <ModuleForm key={id} id={id} title={titles[id] ?? id} schema={schema} values={q.data!.values[id] ?? {}} />
      ))}
    </>
  );
}

function ModuleForm({ id, title, schema, values }: { id: string; title: string; schema: Record<string, ModuleSettingSpec>; values: Record<string, unknown> }) {
  const qc = useQueryClient();
  const [v, setV] = useState<Record<string, unknown>>(values);
  const [dirty, setDirty] = useState(false);
  useEffect(() => { if (!dirty) setV(values); }, [values, dirty]);
  const save = useMutation({ mutationFn: () => api.saveModuleSettings(id, v), onSuccess: () => { setDirty(false); qc.invalidateQueries({ queryKey: ["module-settings"] }); } });
  const set = (k: string, val: unknown) => { setV({ ...v, [k]: val }); setDirty(true); };
  return (
    <div className="panel mb-4 p-5" data-module={id}>
      <div className="mb-3 flex items-center justify-between">
        <div className="text-[13px] font-medium">{title} <span className="mono text-[11px] text-ink-3">module · {id}</span></div>
        <button className="btn" disabled={!dirty || save.isPending} onClick={() => save.mutate()}><Save size={12} /> {dirty ? "Save" : "Saved"}</button>
      </div>
      {save.isError && <div className="mb-2 text-[12px] text-err">{String(save.error)}</div>}
      <div className="grid grid-cols-2 gap-x-4">
        {Object.entries(schema).map(([k, spec]) => (
          <Field key={k} label={spec.label ?? k} hint={spec.help}>
            {spec.type === "bool" ? (
              <label className="flex items-center gap-2"><input type="checkbox" checked={Boolean(v[k])} onChange={(e) => set(k, e.target.checked)} /> {v[k] ? "on" : "off"}</label>
            ) : spec.type === "choice" ? (
              <select className="select" value={String(v[k] ?? "")} onChange={(e) => set(k, e.target.value)}>
                {(spec.choices ?? []).map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            ) : spec.type === "int" ? (
              <input className="input" type="number" value={Number(v[k] ?? 0)} onChange={(e) => set(k, Number(e.target.value))} />
            ) : spec.type === "text" ? (
              <textarea className="input min-h-[70px]" value={String(v[k] ?? "")} onChange={(e) => set(k, e.target.value)} />
            ) : (
              <input className="input" value={String(v[k] ?? "")} onChange={(e) => set(k, e.target.value)} />
            )}
          </Field>
        ))}
      </div>
    </div>
  );
}
