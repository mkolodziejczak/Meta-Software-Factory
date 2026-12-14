import { useMemo } from "react";
import { Background, Controls, Handle, MiniMap, Position, ReactFlow, type Node, type NodeProps } from "@xyflow/react";
import clsx from "clsx";
import type { HarnessSpec, PhaseRecord } from "../lib/api";
import { PHASE_TYPE_META, buildGraph, type GroupNodeData, type PhaseNodeData } from "../lib/graph";

function PhaseNode({ data, selected }: NodeProps<Node<PhaseNodeData>>) {
  const p = data.phase;
  const meta = PHASE_TYPE_META[p.type];
  const counts = data.counts ?? {};
  const countBits = Object.entries(counts).filter(([, n]) => (n ?? 0) > 0);
  return (
    <div className={clsx("phase-node", selected && "selected", `st-${data.status}`)} style={{ borderLeft: data.agentColor ? `3px solid ${data.agentColor}` : undefined }}>
      <Handle type="target" position={Position.Top} />
      <div className="flex items-center gap-2">
        <span className="text-[13px] leading-none" style={{ color: data.agentColor ?? "var(--color-ink-3)" }}>
          {data.agentIcon ?? meta.glyph}
        </span>
        <div className="min-w-0 flex-1">
          <div className="truncate text-[12.5px] font-medium">{p.label ?? p.id}</div>
          <div className="truncate text-[10.5px] text-ink-3">
            {meta.label}
            {p.type === "agent" || p.type === "debate" ? ` · ${data.agentLabel ?? p.agent}` : ""}
            {p.type === "gate" ? ` · ${p.on_fail}` : ""}
            {p.type === "foreach" ? ` · ×${p.concurrency ?? 1}${p.isolation && p.isolation !== "none" ? ` ${p.isolation}` : ""}` : ""}
            {p.type === "until" ? ` · ≤${p.max_rounds}` : ""}
            {p.type === "debate" ? ` · ${p.competitors} way` : ""}
            {p.when ? " · when" : ""}
          </div>
        </div>
        <span className={clsx("status-dot", `s-${data.status === "mixed" ? "failed" : data.status}`)} title={data.status} />
      </div>
      {countBits.length > 1 || (countBits.length === 1 && (countBits[0][1] ?? 0) > 1) ? (
        <div className="mt-1 flex gap-1">
          {countBits.map(([s, n]) => (
            <span key={s} className="chip" style={{ padding: "0 5px", fontSize: 10 }}>
              <span className={clsx("status-dot", `s-${s}`)} style={{ width: 6, height: 6 }} /> {n}
            </span>
          ))}
        </div>
      ) : null}
      <Handle type="source" position={Position.Bottom} />
    </div>
  );
}

function GroupNode({ data, selected }: NodeProps<Node<GroupNodeData>>) {
  const p = data.phase;
  const meta = PHASE_TYPE_META[p.type];
  return (
    <div className={clsx("group-node h-full w-full", selected && "selected")} style={{ borderColor: selected ? "var(--color-accent)" : undefined }}>
      <Handle type="target" position={Position.Top} />
      <div className="group-title flex items-center gap-2">
        <span>{meta.glyph}</span>
        <span>{p.label ?? p.id}</span>
        <span className="normal-case tracking-normal text-ink-3">
          {p.type === "foreach" ? `over ${p.over} · ×${p.concurrency ?? 1}` : p.type === "until" ? `until ${p.until} · ≤${p.max_rounds}` : ""}
        </span>
        <span className={clsx("status-dot", `s-${data.status === "mixed" ? "failed" : data.status}`)} />
      </div>
      <Handle type="source" position={Position.Bottom} />
    </div>
  );
}

const nodeTypes = { phase: PhaseNode, group: GroupNode };

export function PhaseGraph({
  spec,
  records = {},
  selected,
  onSelect,
  liveAgents,
  minimap = true,
}: {
  spec: HarnessSpec;
  records?: Record<string, PhaseRecord>;
  selected?: string | null;
  onSelect?: (id: string | null) => void;
  liveAgents?: Set<string>;
  minimap?: boolean;
}) {
  const { nodes, edges } = useMemo(() => buildGraph(spec, records, { selected, liveAgents }), [spec, records, selected, liveAgents]);
  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      fitView
      fitViewOptions={{ padding: 0.2, maxZoom: 1 }}
      nodesConnectable={false}
      elementsSelectable
      onNodeClick={(_, n) => onSelect?.(n.id)}
      onPaneClick={() => onSelect?.(null)}
      proOptions={{ hideAttribution: true }}
      minZoom={0.2}
    >
      <Background gap={24} size={1} color="#1c2129" />
      <Controls showInteractive={false} />
      {minimap && <MiniMap pannable zoomable nodeColor={() => "#2d333d"} maskColor="rgba(11,13,16,0.7)" />}
    </ReactFlow>
  );
}
