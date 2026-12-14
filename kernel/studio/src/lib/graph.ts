// Spec → React Flow nodes/edges. One deterministic layout shared by the
// editor and the monitor so a phase sits in the same place in both.
//
// Layout: phases stack top-to-bottom. Container phases (foreach/until/group/
// debate-with-judge) render as a group node with their body stacked inside.

import type { Edge, Node } from "@xyflow/react";
import type { HarnessSpec, Phase, PhaseRecord, PhaseStatus } from "./api";

export const NODE_W = 220;
export const NODE_H = 58;
const GAP = 26;
const PAD_X = 18;
const PAD_TOP = 36;
const PAD_BOTTOM = 14;

export interface PhaseNodeData {
  phase: Phase;
  path: string[];
  status: PhaseStatus | "mixed";
  counts?: Partial<Record<PhaseStatus, number>>;
  agentColor?: string | null;
  agentIcon?: string | null;
  agentLabel?: string | null;
  live?: boolean;
  [key: string]: unknown;
}

export interface GroupNodeData {
  phase: Phase;
  path: string[];
  status: PhaseStatus | "mixed";
  [key: string]: unknown;
}

function isContainer(p: Phase): boolean {
  return (p.type === "foreach" || p.type === "until" || p.type === "group") && !!p.body?.length;
}

interface Laid {
  nodes: Node[];
  edges: Edge[];
  height: number;
}

export function aggregateStatus(phaseId: string, records: Record<string, PhaseRecord>): { status: PhaseStatus | "mixed"; counts: Partial<Record<PhaseStatus, number>> } {
  const counts: Partial<Record<PhaseStatus, number>> = {};
  let n = 0;
  for (const [key, rec] of Object.entries(records)) {
    if (rec.phase_id !== phaseId) continue;
    // Exact phase record or its item/round variants.
    if (key !== phaseId && !key.startsWith(phaseId + "[") && !key.startsWith(phaseId + "#")) continue;
    counts[rec.status] = (counts[rec.status] ?? 0) + 1;
    n++;
  }
  if (n === 0) return { status: "pending", counts };
  if (counts.running) return { status: "running", counts };
  if (counts.failed && !counts.passed) return { status: "failed", counts };
  if (counts.failed) return { status: "mixed", counts };
  if (counts.passed) return { status: "passed", counts };
  if (counts.skipped) return { status: "skipped", counts };
  return { status: "pending", counts };
}

export function buildGraph(
  spec: HarnessSpec,
  records: Record<string, PhaseRecord> = {},
  opts: { selected?: string | null; liveAgents?: Set<string> } = {},
): { nodes: Node[]; edges: Edge[] } {
  const laid = layoutList(spec.phases, [], 0, 0, undefined, spec, records, opts);
  return { nodes: laid.nodes, edges: laid.edges };
}

function layoutList(
  phases: Phase[],
  path: string[],
  x: number,
  y: number,
  parentId: string | undefined,
  spec: HarnessSpec,
  records: Record<string, PhaseRecord>,
  opts: { selected?: string | null; liveAgents?: Set<string> },
): Laid {
  const nodes: Node[] = [];
  const edges: Edge[] = [];
  let cy = y;
  let prevId: string | null = null;
  for (const p of phases) {
    const { status, counts } = aggregateStatus(p.id, records);
    const here = [...path, p.id];
    if (isContainer(p)) {
      const inner = layoutList(p.body!, here, PAD_X, PAD_TOP, p.id, spec, records, opts);
      let h = PAD_TOP + inner.height + PAD_BOTTOM;
      // A foreach/debate join or a judge gate sits at the bottom of its container.
      const tail = p.join ?? null;
      if (tail) {
        const tailId = tail.id;
        const ts = aggregateStatus(tailId, records);
        nodes.push(makePhaseNode(tail, here, ts.status, ts.counts, spec, opts, { x: PAD_X, y: h + 4 }, p.id));
        const lastInner = p.body![p.body!.length - 1]?.id;
        if (lastInner) edges.push(edge(lastInner, tailId, status === "running"));
        h += NODE_H + GAP;
      }
      nodes.push({
        id: p.id,
        type: "group",
        position: { x, y: cy },
        data: { phase: p, path, status } satisfies GroupNodeData,
        style: { width: NODE_W + PAD_X * 2, height: h },
        parentId,
        selected: opts.selected === p.id,
        draggable: false,
      });
      nodes.push(...inner.nodes);
      edges.push(...inner.edges);
      if (prevId) edges.push(edge(prevId, p.id, status === "running"));
      prevId = p.id;
      cy += h + GAP;
    } else {
      nodes.push(makePhaseNode(p, path, status, counts, spec, opts, { x, y: cy }, parentId));
      if (prevId) edges.push(edge(prevId, p.id, status === "running"));
      prevId = p.id;
      cy += NODE_H + GAP;
    }
  }
  return { nodes, edges, height: Math.max(cy - y - GAP, NODE_H) };
}

function makePhaseNode(
  p: Phase,
  path: string[],
  status: PhaseStatus | "mixed",
  counts: Partial<Record<PhaseStatus, number>>,
  spec: HarnessSpec,
  opts: { selected?: string | null; liveAgents?: Set<string> },
  position: { x: number; y: number },
  parentId?: string,
): Node {
  const agent = p.agent ? spec.agents[p.agent] : undefined;
  return {
    id: p.id,
    type: "phase",
    position,
    parentId,
    draggable: false,
    selected: opts.selected === p.id,
    data: {
      phase: p,
      path,
      status,
      counts,
      agentColor: agent?.color ?? null,
      agentIcon: agent?.icon ?? null,
      agentLabel: agent?.label ?? agent?.id ?? null,
      live: opts.liveAgents?.has(p.id) ?? false,
    } satisfies PhaseNodeData,
  };
}

function edge(a: string, b: string, animated: boolean): Edge {
  return { id: `${a}->${b}`, source: a, target: b, className: animated ? "animated" : undefined, type: "smoothstep" };
}

export const PHASE_TYPE_META: Record<string, { label: string; glyph: string; hint: string }> = {
  agent: { label: "Agent", glyph: "◆", hint: "One agent invocation with a brief and the forwarded context." },
  gate: { label: "Gate", glyph: "▣", hint: "Deterministic script whose verdict can halt, retry or escalate." },
  foreach: { label: "Foreach", glyph: "⫶", hint: "Map a body over a work list; concurrency N with worktree isolation fans out." },
  until: { label: "Until", glyph: "↻", hint: "Repeat a body until a predicate holds, capped at max_rounds." },
  debate: { label: "Debate", glyph: "⚖", hint: "N competitors attempt the same task; a judge picks the winner. Opt-in." },
  subharness: { label: "Sub-swarm", glyph: "⧉", hint: "Run another harness as a child run, optionally fanned out." },
  group: { label: "Group", glyph: "▢", hint: "A plain sequence with one shared `when`." },
};

export function walkPhases(phases: Phase[], path: string[] = []): { phase: Phase; path: string[] }[] {
  const out: { phase: Phase; path: string[] }[] = [];
  for (const p of phases) {
    out.push({ phase: p, path });
    if (p.body?.length) out.push(...walkPhases(p.body, [...path, p.id]));
    if (p.join) out.push({ phase: p.join, path: [...path, p.id] });
    if (p.judge_gate) out.push({ phase: p.judge_gate, path: [...path, p.id] });
  }
  return out;
}

export function findPhase(phases: Phase[], id: string): Phase | undefined {
  return walkPhases(phases).find((w) => w.phase.id === id)?.phase;
}

/** Immutable update of a phase anywhere in the tree. */
export function updatePhase(phases: Phase[], id: string, fn: (p: Phase) => Phase): Phase[] {
  return phases.map((p) => {
    if (p.id === id) return fn(p);
    const next: Phase = { ...p };
    if (p.body) next.body = updatePhase(p.body, id, fn);
    if (p.join && p.join.id === id) next.join = fn(p.join);
    if (p.judge_gate && p.judge_gate.id === id) next.judge_gate = fn(p.judge_gate);
    return next;
  });
}

export function removePhase(phases: Phase[], id: string): Phase[] {
  return phases
    .filter((p) => p.id !== id)
    .map((p) => (p.body ? { ...p, body: removePhase(p.body, id) } : p));
}

/** Insert `phase` after `afterId` in whatever list contains it (or at the end of the root). */
export function insertAfter(phases: Phase[], afterId: string | null, phase: Phase): Phase[] {
  if (!afterId) return [...phases, phase];
  const idx = phases.findIndex((p) => p.id === afterId);
  if (idx >= 0) {
    const out = phases.slice();
    out.splice(idx + 1, 0, phase);
    return out;
  }
  return phases.map((p) => (p.body ? { ...p, body: insertAfter(p.body, afterId, phase) } : p));
}

export function insertInto(phases: Phase[], containerId: string, phase: Phase): Phase[] {
  return phases.map((p) => {
    if (p.id === containerId) return { ...p, body: [...(p.body ?? []), phase] };
    if (p.body) return { ...p, body: insertInto(p.body, containerId, phase) };
    return p;
  });
}

export function movePhase(phases: Phase[], id: string, dir: -1 | 1): Phase[] {
  const idx = phases.findIndex((p) => p.id === id);
  if (idx >= 0) {
    const j = idx + dir;
    if (j < 0 || j >= phases.length) return phases;
    const out = phases.slice();
    [out[idx], out[j]] = [out[j], out[idx]];
    return out;
  }
  return phases.map((p) => (p.body ? { ...p, body: movePhase(p.body, id, dir) } : p));
}

export function newPhase(type: Phase["type"], existing: Set<string>): Phase {
  let n = 1;
  let id = `${type}_${n}`;
  while (existing.has(id)) id = `${type}_${++n}`;
  const base: Phase = { id, type, produces: [] };
  switch (type) {
    case "agent":
      return { ...base, agent: "", context: { docs: true, prior_summaries: true, artifacts: [], codebase_maps: false, item: true, board: true, extra: "" } };
    case "gate":
      return { ...base, run: `gates/${id}.py`, args: [], interpreter: ["uv", "run"], on_fail: "halt", max_retries: 0, timeout_s: 1800, cwd: "." };
    case "foreach":
      return { ...base, over: "artifacts.tasks", item_id: "id", concurrency: 1, isolation: "none", body: [], continue_on_error: true };
    case "until":
      return { ...base, until: "not artifacts.fix_plan.exists", max_rounds: 4, stop_on_no_progress: true, body: [] };
    case "debate":
      return { ...base, agent: "", competitors: 3, variants: [], isolation: "worktree", judge_agent: "", on_winner: "promote", context: { docs: true, prior_summaries: false, artifacts: [], codebase_maps: false, item: true, board: true, extra: "" } };
    case "subharness":
      return { ...base, harness: "", inputs: {}, concurrency: 1, continue_on_error: true, collect: {} };
    default:
      return { ...base, body: [] };
  }
}
