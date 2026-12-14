// Starting one of the factory's fixed pipelines (Configure, Explore) with its inputs, in the
// factory's default workspace, then going to the run.

import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { Workflow } from "../../lib/v";
import { useSystem } from "../../modules/registry";
import { Button, Dialog, Field, Input, Select, Textarea, Toggle, humanize, useToast } from "../../ds";

type Inputs = Workflow["inputs"];

export function LaunchDialog({ open, onClose, harnessId, title, description, start, inputs }: {
  open: boolean; onClose: () => void; harnessId: string; title: string; description?: ReactNode; start: string; inputs: Inputs;
}) {
  const nav = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const sys = useSystem();
  const workspace = sys.data?.factory?.default_workspace ?? "";
  const [values, setValues] = useState<Record<string, unknown>>({});
  useEffect(() => { if (open) setValues(Object.fromEntries(inputs.filter((i) => i.default !== undefined && i.default !== null).map((i) => [i.name, i.default]))); }, [open, inputs]);
  const m = useMutation({
    mutationFn: () => api.launch({ harness_id: harnessId, workspace, inputs: Object.fromEntries(Object.entries(values).filter(([, x]) => x !== "" && x !== undefined)) }),
    onSuccess: (r) => { toast("Started", "pass"); qc.invalidateQueries({ queryKey: ["home"] }); qc.invalidateQueries({ queryKey: ["work"] }); onClose(); nav(`/work/${r.state.run_id}`); },
    onError: (e) => toast(`Not started: ${(e as Error).message}`, "fail"),
  });
  const set = (k: string, x: unknown) => setValues((v) => ({ ...v, [k]: x }));
  const missing = inputs.some((i) => i.required && (values[i.name] === undefined || values[i.name] === ""));
  return (
    <Dialog open={open} onClose={onClose} title={title} description={description}
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" busy={m.isPending} disabled={missing || !workspace} onClick={() => m.mutate()}>{start}</Button></>}>
      {inputs.map((i) => {
        const id = `launch-${i.name}`;
        const label = i.label || humanize(i.name);
        if (i.kind === "bool") return <div key={i.name} className="mb-4"><Toggle checked={Boolean(values[i.name])} onChange={(x) => set(i.name, x)} label={label} description={i.help ?? undefined} /></div>;
        return (
          <Field key={i.name} label={label} hint={i.help ?? undefined} htmlFor={id}>
            {i.kind === "choice" ? (
              <Select id={id} value={String(values[i.name] ?? "")} onChange={(e) => set(i.name, e.target.value)}>
                {(i.choices ?? []).map((c) => <option key={c} value={c}>{humanize(c)}</option>)}
              </Select>
            ) : i.kind === "text" ? <Textarea id={id} rows={3} value={String(values[i.name] ?? "")} onChange={(e) => set(i.name, e.target.value)} />
              : i.kind === "int" ? <Input id={id} type="number" value={String(values[i.name] ?? "")} onChange={(e) => set(i.name, e.target.value === "" ? "" : Number(e.target.value))} />
                : <Input id={id} value={String(values[i.name] ?? "")} onChange={(e) => set(i.name, e.target.value)} />}
          </Field>
        );
      })}
      <p className="text-[12.5px] text-ink-3">{workspace ? <>Works in <span className="font-mono">{workspace}</span>. It runs on your coding agent and costs what a run costs; you can follow it and stop it.</> : "This factory has no workspace folder to work in."}</p>
    </Dialog>
  );
}
