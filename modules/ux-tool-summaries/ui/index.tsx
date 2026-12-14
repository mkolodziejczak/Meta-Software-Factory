import { useQuery } from "@tanstack/react-query";
import { api } from "@kernel/lib/api";
import type { StudioModule } from "@kernel/modules/types";

interface Row { kind: "tool" | "narration"; ts?: string; agent: string; phase?: string; text: string; tool?: string }

function useSummaries(runId: string, live: boolean) {
  return useQuery({
    queryKey: ["tool-summaries", runId],
    queryFn: () => api.module<{ items: Row[] }>("ux-tool-summaries", `/runs/${runId}`),
    refetchInterval: live ? 3000 : false,
  });
}

function SummaryTab({ runId, run }: { runId: string; run: any }) {
  const q = useSummaries(runId, Boolean(run?.live));
  const items = q.data?.items ?? [];
  if (!items.length) return <div className="p-4 text-ink-3">No tool calls yet.</div>;
  let lastAgent = "";
  return (
    <div className="h-full overflow-auto p-2">
      {items.map((r, i) => {
        const head = r.agent !== lastAgent;
        lastAgent = r.agent;
        return (
          <div key={i}>
            {head && <div className="mt-3 mb-1 text-[11px] uppercase tracking-wide text-ink-3">@{r.agent || "agent"}{r.phase ? ` · ${r.phase}` : ""}</div>}
            {r.kind === "narration"
              ? <div className="my-1 rounded border border-line bg-panel-2 px-3 py-2 text-[12.5px] text-ink">{r.text}</div>
              : <div className="flex gap-2 px-1 py-0.5 text-[12px] text-ink-2"><span className="mono w-16 shrink-0 text-[10.5px] text-ink-3">{r.ts ? new Date(r.ts).toLocaleTimeString() : ""}</span><span className="truncate">{r.text}</span></div>}
          </div>
        );
      })}
    </div>
  );
}

function NowPanel({ runId, run }: { runId: string; run: any }) {
  const q = useSummaries(runId, Boolean(run?.live));
  const items = (q.data?.items ?? []).slice(-6).reverse();
  if (!items.length) return null;
  return (
    <div className="panel p-3 text-[12px]">
      <div className="label">now</div>
      {items.map((r, i) => (
        <div key={i} className={r.kind === "narration" ? "my-1 text-ink" : "truncate text-ink-2"}>
          <span className="text-ink-3">@{r.agent} </span>{r.text}
        </div>
      ))}
    </div>
  );
}

const mod: StudioModule = {
  id: "ux-tool-summaries",
  runTabs: [{ id: "summary", label: "summary", component: SummaryTab }],
  runPanels: [NowPanel],
};
export default mod;
