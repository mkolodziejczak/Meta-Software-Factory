import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Loader2, XCircle } from "lucide-react";
import { mf, type Job } from "./mf";

export function JobLog({ id, onDone }: { id: string; onDone?: (j: Job) => void }) {
  const q = useQuery({
    queryKey: ["mf-job", id],
    queryFn: async () => { const j = await mf.job(id); if (j.status !== "running") onDone?.(j); return j; },
    refetchInterval: (qq) => (qq.state.data?.status === "running" || !qq.state.data ? 1500 : false),
  });
  const j = q.data;
  if (!j) return <div className="text-ink-3">starting…</div>;
  const checks: { name: string; passed: boolean; detail: string }[] | undefined = j.result?.checks ?? (Array.isArray(j.result) ? j.result : undefined);
  return (
    <div className="panel p-3">
      <div className="mb-2 flex items-center gap-2 text-[12.5px]">
        {j.status === "running" ? <Loader2 size={14} className="animate-spin text-run" /> : j.status === "done" ? <CheckCircle2 size={14} className="text-ok" /> : <XCircle size={14} className="text-err" />}
        <span className="font-medium">{j.kind}</span> <span className="text-ink-3">{j.status}</span>
      </div>
      <pre className="mono max-h-60 overflow-auto whitespace-pre-wrap text-[11px] text-ink-2">{j.log.join("\n")}</pre>
      {checks && (
        <div className="mt-2">
          {checks.map((c) => (
            <div key={c.name} className="py-0.5 text-[12px]">
              <span className={c.passed ? "text-ok" : "text-err"}>{c.passed ? "PASS" : "FAIL"}</span> {c.name}
              {c.detail && <div className="mono ml-10 whitespace-pre-wrap text-[11px] text-ink-3">{c.detail}</div>}
            </div>
          ))}
        </div>
      )}
      {j.error && <pre className="mono mt-2 whitespace-pre-wrap text-[11px] text-err">{j.error}</pre>}
      {j.status === "done" && j.result && !checks && <pre className="mono mt-2 max-h-60 overflow-auto whitespace-pre-wrap text-[11px] text-ink-2">{JSON.stringify(j.result, null, 2)}</pre>}
    </div>
  );
}
