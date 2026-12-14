import { useQuery } from "@tanstack/react-query";
import { mf } from "./mf";

export function KernelPage() {
  const q = useQuery({ queryKey: ["mf-kernel"], queryFn: mf.kernel });
  return (
    <div className="mx-auto max-w-3xl px-6 py-6">
      <h1 className="text-[20px] font-semibold tracking-tight">Kernel</h1>
      <p className="mb-4 text-ink-2">The engine and studio every factory (and this metafactory) is built on.</p>
      {q.data && (
        <div className="panel p-4">
          <div className="text-[13px]">version <b>{q.data.version}</b> · content hash <span className="mono">{q.data.hash}</span></div>
          <div className="mono mt-1 text-[11.5px] text-ink-3">{q.data.path}</div>
          <pre className="mt-3 whitespace-pre-wrap text-[12px] text-ink-2">{q.data.upstream}</pre>
        </div>
      )}
    </div>
  );
}
