// A module's settings form, rendered from the schema its engine part declares.

import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, type ModuleSettingSpec } from "../../lib/api";
import { Button, Field, Input, Select, Textarea, Toggle, humanize, useToast } from "../../ds";

export function ModuleSettingsForm({ id, schema, values }: { id: string; schema: Record<string, ModuleSettingSpec>; values: Record<string, unknown> }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [v, setV] = useState<Record<string, unknown>>(values);
  const [dirty, setDirty] = useState(false);
  useEffect(() => { if (!dirty) setV(values); }, [values, dirty]);
  const save = useMutation({
    mutationFn: () => api.saveModuleSettings(id, v),
    onSuccess: () => { setDirty(false); qc.invalidateQueries({ queryKey: ["module-settings"] }); toast("Settings saved", "pass"); },
    onError: (e) => toast(`Not saved: ${(e as Error).message}`, "fail"),
  });
  const set = (k: string, val: unknown) => { setV({ ...v, [k]: val }); setDirty(true); };
  const value = (k: string, spec: ModuleSettingSpec) => (v[k] === undefined ? spec.default : v[k]);
  return (
    <div>
      {Object.entries(schema).map(([k, spec]) => {
        const fid = `ms-${id}-${k}`;
        const label = spec.label ?? humanize(k);
        if (spec.type === "bool") return <div key={k} className="mb-4"><Toggle checked={Boolean(value(k, spec))} onChange={(on) => set(k, on)} label={label} description={spec.help} /></div>;
        return (
          <Field key={k} label={label} hint={spec.help} htmlFor={fid}>
            {spec.type === "choice" ? (
              <Select id={fid} value={String(value(k, spec) ?? "")} onChange={(e) => set(k, e.target.value)}>
                {(spec.choices ?? []).map((c) => <option key={c} value={c}>{humanize(c)}</option>)}
              </Select>
            ) : spec.type === "int" ? (
              <Input id={fid} type="number" className="max-w-[180px]" value={Number(value(k, spec) ?? 0)} onChange={(e) => set(k, Number(e.target.value))} />
            ) : spec.type === "text" ? (
              <Textarea id={fid} rows={4} value={String(value(k, spec) ?? "")} onChange={(e) => set(k, e.target.value)} />
            ) : (
              <Input id={fid} value={String(value(k, spec) ?? "")} onChange={(e) => set(k, e.target.value)} />
            )}
          </Field>
        );
      })}
      <div className="flex items-center gap-2">
        <Button variant="primary" disabled={!dirty} busy={save.isPending} onClick={() => save.mutate()}>Save settings</Button>
        {dirty && <Button variant="ghost" onClick={() => { setDirty(false); setV(values); }}>Discard</Button>}
      </div>
    </div>
  );
}
