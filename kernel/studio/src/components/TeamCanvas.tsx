// The org chart: roles as cards, sub-teams as boxes you drag roles into,
// channels as lines you draw. The canvas IS the roster — everything it shows
// is the TeamSpec, and every gesture edits the TeamSpec.

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Background,
  BaseEdge,
  Controls,
  EdgeLabelRenderer,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  getBezierPath,
  useReactFlow,
  type Connection,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeChange,
  type NodeProps,
  useNodesState,
} from "@xyflow/react";
import clsx from "clsx";
import { Link2, Plus, Sparkles, Users } from "lucide-react";
import type { Channel, Role, SharedAgent, Team, TeamSpec } from "../lib/api";

export type Selection = { kind: "role"; id: string } | { kind: "team"; id: string } | { kind: "channel"; index: number } | null;

const CARD_W = 200;
const CARD_H = 64;
const PAD = 18;
const HEAD = 34;

const KIND_COLOR: Record<string, string> = { consult: "var(--color-run)", delegate: "var(--color-warn)", report: "var(--color-ink-3)", broadcast: "var(--color-wait)", reports_to: "var(--color-line-2)" };

// ---------------------------------------------------------------------------
// Nodes
// ---------------------------------------------------------------------------

type RoleData = { role: Role; isLead: boolean; leadsTeam: string | null; selected: boolean; agentLabel?: string | null; [k: string]: unknown };
type TeamData = { team: Team; selected: boolean; [k: string]: unknown };

function RoleNode({ data }: NodeProps<Node<RoleData>>) {
  const r = data.role;
  return (
    <div className={clsx("phase-node", data.selected && "selected")} style={{ width: CARD_W, borderLeft: `3px solid ${r.color ?? (r.ref ? "var(--color-wait)" : data.isLead ? "var(--color-accent)" : "var(--color-line-2)")}` }}>
      <Handle type="target" position={Position.Top} id="in" />
      <Handle type="target" position={Position.Left} id="inl" style={{ top: "50%" }} />
      <div className="flex items-center gap-2">
        <span className="text-[14px] leading-none">{r.ref ? <Link2 size={13} className="text-wait" /> : (r.icon ?? (data.isLead ? "🧠" : "◆"))}</span>
        <div className="min-w-0 flex-1">
          <div className="truncate text-[12.5px] font-medium">{r.label || data.agentLabel || r.id}</div>
          <div className="truncate text-[10.5px] text-ink-3">{data.isLead ? (r.ref ? "lead · standing agent" : "lead") : r.ref ? `standing agent` : (r.description || r.id)}{data.leadsTeam ? ` · leads ${data.leadsTeam}` : ""}</div>
        </div>
      </div>
      <Handle type="source" position={Position.Bottom} id="out" />
      <Handle type="source" position={Position.Right} id="outr" style={{ top: "50%" }} />
    </div>
  );
}

function TeamNode({ data }: NodeProps<Node<TeamData>>) {
  return (
    <div className={clsx("group-node h-full w-full", data.selected && "selected")} style={{ borderColor: data.selected ? "var(--color-accent)" : undefined, borderStyle: "solid", background: "rgba(23,27,33,0.6)" }}>
      <Handle type="target" position={Position.Top} id="in" style={{ left: 24 }} />
      <div className="group-title flex items-center gap-2"><Users size={11} /> {data.team.label || data.team.id}<span className="normal-case tracking-normal text-ink-3">· lead {data.team.lead}{data.team.purpose ? ` · ${data.team.purpose}` : ""}</span></div>
      <Handle type="source" position={Position.Bottom} id="out" style={{ left: 24 }} />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Edges
// ---------------------------------------------------------------------------

type ChanData = { kind: string; note?: string; index: number; selected: boolean; [k: string]: unknown };

function ChannelEdge({ id, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, data, markerEnd }: EdgeProps<Edge<ChanData>>) {
  const [path, lx, ly] = getBezierPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition });
  const kind = data?.kind ?? "consult";
  const color = KIND_COLOR[kind] ?? "var(--color-run)";
  const isReport = kind === "reports_to";
  return (
    <>
      <BaseEdge id={id} path={path} markerEnd={markerEnd} style={{ stroke: color, strokeWidth: data?.selected ? 2.5 : 1.5, strokeDasharray: isReport ? undefined : "6 4", opacity: isReport ? 0.7 : 1 }} />
      {!isReport && (
        <EdgeLabelRenderer>
          <div className="nodrag nopan pointer-events-none absolute rounded border bg-panel px-1.5 py-0.5 text-[10px]" style={{ transform: `translate(-50%, -50%) translate(${lx}px, ${ly}px)`, borderColor: color, color }}>
            {kind}{data?.note ? ` · ${data.note}` : ""}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  );
}

const nodeTypes = { role: RoleNode, team: TeamNode };
const edgeTypes = { channel: ChannelEdge };

// ---------------------------------------------------------------------------
// Layout helpers
// ---------------------------------------------------------------------------

type Pos = { x: number; y: number };

function autoLayout(t: TeamSpec): { roles: Record<string, Pos>; teams: Record<string, Pos> } {
  const roles: Record<string, Pos> = {};
  const teams: Record<string, Pos> = {};
  const members = new Set(t.teams.flatMap((st) => [st.lead, ...st.members]));
  const internal = t.roles.filter((r) => r.id !== "lead" && !r.ref);
  const external = t.roles.filter((r) => r.ref);
  const loose = internal.filter((r) => !members.has(r.id));
  const cols = Math.max(t.teams.length, 1);
  const teamW = Math.max(CARD_W + PAD * 2, 2 * CARD_W + PAD * 3);
  const totalW = t.teams.length ? cols * (teamW + 40) : Math.max(loose.length, 1) * (CARD_W + 30);
  roles["lead"] = { x: totalW / 2 - CARD_W / 2, y: 0 };
  let x = 0;
  const yTeams = CARD_H + 90;
  t.teams.forEach((st) => {
    teams[st.id] = { x, y: yTeams };
    roles[st.lead] = { x: x + PAD + (teamW - PAD * 2 - CARD_W) / 2, y: yTeams + HEAD };
    st.members.filter((m) => m !== st.lead).forEach((m, i) => {
      roles[m] = { x: x + PAD + (i % 2) * (CARD_W + PAD), y: yTeams + HEAD + CARD_H + PAD + Math.floor(i / 2) * (CARD_H + PAD) };
    });
    x += teamW + 40;
  });
  const yLoose = t.teams.length ? yTeams + HEAD + CARD_H * 3 + PAD * 4 : yTeams;
  loose.forEach((r, i) => { roles[r.id] = { x: i * (CARD_W + 30), y: yLoose }; });
  external.forEach((r, i) => { roles[r.id] = { x: Math.max(totalW, 2 * CARD_W) + 80, y: yTeams + i * (CARD_H + 20) }; });
  return { roles, teams };
}

function teamBox(st: Team, pos: Record<string, Pos>, stored?: Pos & { w?: number; h?: number }): { x: number; y: number; w: number; h: number } {
  const ids = [st.lead, ...st.members].filter((id) => pos[id]);
  if (ids.length === 0) return { x: stored?.x ?? 0, y: stored?.y ?? 0, w: stored?.w ?? CARD_W + PAD * 2, h: stored?.h ?? HEAD + CARD_H + PAD };
  const xs = ids.map((id) => pos[id].x), ys = ids.map((id) => pos[id].y);
  const minX = Math.min(...xs) - PAD, minY = Math.min(...ys) - HEAD;
  const maxX = Math.max(...xs) + CARD_W + PAD, maxY = Math.max(...ys) + CARD_H + PAD;
  return { x: minX, y: minY, w: maxX - minX, h: maxY - minY };
}

// ---------------------------------------------------------------------------
// Canvas
// ---------------------------------------------------------------------------

export function TeamCanvas(props: { team: TeamSpec; update: (patch: Partial<TeamSpec>) => void; shared: SharedAgent[]; selection: Selection; onSelect: (s: Selection) => void }) {
  return (
    <ReactFlowProvider>
      <Canvas {...props} />
    </ReactFlowProvider>
  );
}

function Canvas({ team: t, update, shared, selection, onSelect }: { team: TeamSpec; update: (patch: Partial<TeamSpec>) => void; shared: SharedAgent[]; selection: Selection; onSelect: (s: Selection) => void }) {
  const rf = useReactFlow();
  const [drawMode, setDrawMode] = useState<"channel" | "reports_to">("channel");
  const [pendingEdge, setPendingEdge] = useState<{ from: string; to: string } | null>(null);

  // Positions: stored layout, filled in by auto-layout for anything missing.
  const positions = useMemo(() => {
    const auto = autoLayout(t);
    const roles = { ...auto.roles, ...(t.layout?.roles ?? {}) };
    return { roles, teamsAuto: auto.teams };
  }, [t]);

  const boxes = useMemo(() => Object.fromEntries(t.teams.map((st) => [st.id, teamBox(st, positions.roles, t.layout?.teams?.[st.id])])), [t.teams, positions.roles, t.layout]);
  const memberOf = useMemo(() => { const m: Record<string, string> = {}; for (const st of t.teams) for (const id of [st.lead, ...st.members]) m[id] = st.id; return m; }, [t.teams]);

  const built: Node[] = useMemo(() => {
    const out: Node[] = [];
    for (const st of t.teams) {
      const b = boxes[st.id];
      out.push({ id: `team:${st.id}`, type: "team", position: { x: b.x, y: b.y }, style: { width: b.w, height: b.h, zIndex: -1 }, data: { team: st, selected: selection?.kind === "team" && selection.id === st.id } satisfies TeamData, draggable: true, selectable: true });
    }
    for (const r of t.roles) {
      const p = positions.roles[r.id] ?? { x: 0, y: 0 };
      const parent = memberOf[r.id];
      const rel = parent ? { x: p.x - boxes[parent].x, y: p.y - boxes[parent].y } : p;
      out.push({
        id: r.id, type: "role", position: rel, parentId: parent ? `team:${parent}` : undefined,
        data: { role: r, isLead: r.id === "lead", leadsTeam: t.teams.find((st) => st.lead === r.id)?.id ?? null, selected: selection?.kind === "role" && selection.id === r.id, agentLabel: r.ref ? (shared.find((a) => a.id === r.ref)?.label ?? r.ref) : null } satisfies RoleData,
        draggable: true, selectable: true, zIndex: 1,
      });
    }
    return out;
  }, [t.roles, t.teams, boxes, positions.roles, memberOf, selection]);

  // While a card is being dragged React Flow owns the positions; the spec is
  // only written on drop. That is what stops the rebuild-per-frame flicker.
  const [nodes, setNodes, onNodesChange] = useNodesState(built);
  useEffect(() => { setNodes(built); }, [built, setNodes]);

  const edges: Edge[] = useMemo(() => {
    const out: Edge[] = [];
    for (const r of t.roles) {
      if (r.reports_to && t.roles.some((x) => x.id === r.reports_to)) {
        out.push({ id: `rep:${r.id}`, source: r.id, sourceHandle: "out", target: r.reports_to, targetHandle: "in", type: "channel", data: { kind: "reports_to", index: -1, selected: false }, markerEnd: { type: MarkerType.ArrowClosed, color: "#2d333d" } });
      }
    }
    t.channels.forEach((c, i) => {
      const src = t.teams.some((st) => st.id === c.from) ? `team:${c.from}` : c.from;
      const dst = t.teams.some((st) => st.id === c.to) ? `team:${c.to}` : c.to;
      out.push({ id: `ch:${i}`, source: src, sourceHandle: src.startsWith("team:") ? "out" : "outr", target: dst, targetHandle: dst.startsWith("team:") ? "in" : "inl", type: "channel", data: { kind: c.kind, note: c.note, index: i, selected: selection?.kind === "channel" && selection.index === i }, markerEnd: { type: MarkerType.ArrowClosed, color: KIND_COLOR[c.kind] } });
    });
    return out;
  }, [t.roles, t.channels, t.teams, selection]);

  // --- gestures -----------------------------------------------------------

  const absoluteOf = useCallback((n: Node, all: Node[]): Pos => {
    if (!n.parentId) return n.position;
    const parent = all.find((x) => x.id === n.parentId);
    return parent ? { x: n.position.x + parent.position.x, y: n.position.y + parent.position.y } : n.position;
  }, []);

  const onNodeDragStop = useCallback((_: unknown, dragged: Node, draggedNodes: Node[]) => {
    // Commit every moved node's absolute position; then apply membership to any role dropped in/out of a box.
    const all = nodes;
    const rolePatch: Record<string, Pos> = {};
    const moved = draggedNodes.length ? draggedNodes : [dragged];
    for (const n of moved) {
      const live = all.find((x) => x.id === n.id) ?? n;
      if (live.id.startsWith("team:")) {
        const st = t.teams.find((x) => x.id === live.id.slice(5));
        if (!st) continue;
        for (const id of [st.lead, ...st.members]) {
          const child = all.find((x) => x.id === id);
          if (child) rolePatch[id] = absoluteOf({ ...child, parentId: live.id }, [live, ...all.filter((x) => x.id !== live.id)]);
        }
      } else {
        rolePatch[live.id] = absoluteOf(live, all);
      }
    }
    const patch: Partial<TeamSpec> = { layout: { roles: { ...(t.layout?.roles ?? {}), ...rolePatch }, teams: t.layout?.teams ?? {} } };

    if (!dragged.id.startsWith("team:")) {
      const r = t.roles.find((x) => x.id === dragged.id);
      if (r && r.id !== "lead" && !r.ref) {
        const abs = rolePatch[dragged.id];
        const cx = abs.x + CARD_W / 2, cy = abs.y + CARD_H / 2;
        // Boxes as currently drawn (their own position may have been dragged too).
        const into = t.teams.find((st) => {
          const box = all.find((x) => x.id === `team:${st.id}`);
          if (!box) return false;
          const w = Number((box.style as { width?: number })?.width ?? 0), h = Number((box.style as { height?: number })?.height ?? 0);
          return cx >= box.position.x && cx <= box.position.x + w && cy >= box.position.y && cy <= box.position.y + h;
        })?.id ?? null;
        const current = memberOf[dragged.id] ?? null;
        const isSubLead = current ? t.teams.find((x) => x.id === current)?.lead === dragged.id : false;
        if (into !== current && !isSubLead) {
          const newLead = into ? t.teams.find((x) => x.id === into)!.lead : "lead";
          patch.teams = t.teams.map((st) => ({ ...st, members: st.id === into ? Array.from(new Set([...st.members, dragged.id])) : st.members.filter((m) => m !== dragged.id) }));
          patch.roles = t.roles.map((x) => (x.id === dragged.id ? { ...x, reports_to: newLead } : x));
        }
      }
    }
    update(patch);
  }, [nodes, t.roles, t.teams, t.layout, memberOf, absoluteOf, update]);

  const onConnect = useCallback((c: Connection) => {
    if (!c.source || !c.target || c.source === c.target) return;
    const a = c.source.replace(/^team:/, ""), b = c.target.replace(/^team:/, "");
    if (drawMode === "reports_to") {
      if (c.source.startsWith("team:") || c.target.startsWith("team:")) return;
      // Membership follows the reporting line: reporting to a sub-team lead joins that sub-team;
      // reporting to the top lead leaves any sub-team.
      const joins = t.teams.find((st) => st.lead === b);
      update({
        roles: t.roles.map((r) => (r.id === a ? { ...r, reports_to: b } : r)),
        teams: t.teams.map((st) => {
          if (st.lead === a) return st; // a sub-team lead keeps its own team whatever it reports to
          if (joins && st.id === joins.id) return { ...st, members: Array.from(new Set([...st.members, a])) };
          if (joins || b === "lead") return { ...st, members: st.members.filter((m) => m !== a) };
          return st;
        }),
      });
      return;
    }
    if (t.channels.some((x) => x.from === a && x.to === b)) { onSelect({ kind: "channel", index: t.channels.findIndex((x) => x.from === a && x.to === b) }); return; }
    setPendingEdge({ from: a, to: b });
  }, [drawMode, t.roles, t.channels, update, onSelect]);

  const addChannel = (kind: Channel["kind"], both: boolean) => {
    if (!pendingEdge) return;
    const add: Channel[] = [{ from: pendingEdge.from, to: pendingEdge.to, kind, note: "" }];
    if (both && !t.channels.some((x) => x.from === pendingEdge.to && x.to === pendingEdge.from)) add.push({ from: pendingEdge.to, to: pendingEdge.from, kind, note: "" });
    update({ channels: [...t.channels, ...add] });
    onSelect({ kind: "channel", index: t.channels.length });
    setPendingEdge(null);
  };

  const addRole = () => {
    let n = t.roles.length; let id = `role_${n}`;
    while (t.roles.some((r) => r.id === id)) id = `role_${++n}`;
    // With a sub-team selected (or a member of one), the new role joins that sub-team.
    const into = selection?.kind === "team" ? selection.id : selection?.kind === "role" ? (memberOf[selection.id] ?? null) : null;
    const st = into ? t.teams.find((x) => x.id === into) : undefined;
    let pos: Pos;
    if (st) {
      const b = boxes[st.id];
      const n2 = st.members.length;
      pos = { x: b.x + PAD + (n2 % 2) * (CARD_W + PAD), y: b.y + HEAD + CARD_H + PAD + Math.floor(n2 / 2) * (CARD_H + PAD) };
    } else {
      const center = rf.screenToFlowPosition({ x: window.innerWidth / 2, y: window.innerHeight / 2 });
      pos = { x: center.x - CARD_W / 2, y: center.y };
    }
    update({
      roles: [...t.roles, { id, label: "", description: "", instructions: "", reports_to: st ? st.lead : "lead", may_delegate_to: [], may_consult: [] }],
      teams: st ? t.teams.map((x) => (x.id === st.id ? { ...x, members: [...x.members, id] } : x)) : t.teams,
      layout: { ...(t.layout ?? {}), roles: { ...(t.layout?.roles ?? {}), [id]: pos } },
    });
    onSelect({ kind: "role", id });
  };
  const addTeam = () => {
    let n = t.teams.length + 1; let id = `team_${n}`;
    while (t.teams.some((x) => x.id === id)) id = `team_${++n}`;
    // A sub-team needs a lead: create one alongside.
    const leadId = `${id}_lead`;
    const center = rf.screenToFlowPosition({ x: window.innerWidth / 2, y: window.innerHeight / 2 });
    update({
      roles: [...t.roles, { id: leadId, label: `${id} lead`, description: "Leads this sub-team; runs its members when a step is assigned to it.", instructions: "", reports_to: "lead", may_delegate_to: [], may_consult: [] }],
      teams: [...t.teams, { id, lead: leadId, members: [], purpose: "" }],
      layout: { ...(t.layout ?? {}), roles: { ...(t.layout?.roles ?? {}), [leadId]: { x: center.x - CARD_W / 2, y: center.y } } },
    });
    onSelect({ kind: "team", id });
  };
  const addShared = (aid: string) => {
    if (t.roles.some((r) => r.id === aid)) return;
    update({ roles: [...t.roles, { id: aid, ref: aid, reports_to: null, may_delegate_to: [], may_consult: [] }], channels: [...t.channels, { from: "lead", to: aid, kind: "consult", note: "" }] });
    onSelect({ kind: "role", id: aid });
  };
  const relayout = () => { const a = autoLayout(t); update({ layout: { roles: a.roles, teams: {} } }); setTimeout(() => rf.fitView({ padding: 0.2 }), 50); };

  return (
    <div className="relative h-full">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        onNodesChange={onNodesChange}
        onNodeDragStop={onNodeDragStop}
        onConnect={onConnect}
        onNodeClick={(_, n) => onSelect(n.id.startsWith("team:") ? { kind: "team", id: n.id.slice(5) } : { kind: "role", id: n.id })}
        onEdgeClick={(_, e) => { const d = e.data as ChanData | undefined; if (d && d.index >= 0) onSelect({ kind: "channel", index: d.index }); }}
        onPaneClick={() => onSelect(null)}
        fitView
        fitViewOptions={{ padding: 0.25, maxZoom: 1 }}
        minZoom={0.2}
        connectionLineStyle={{ stroke: drawMode === "channel" ? "var(--color-run)" : "var(--color-ink-3)", strokeDasharray: drawMode === "channel" ? "6 4" : undefined }}
        proOptions={{ hideAttribution: true }}
        deleteKeyCode={null}
      >
        <Background gap={24} size={1} color="#1c2129" />
        <Controls showInteractive={false} />
      </ReactFlow>

      <div className="absolute left-3 top-3 flex items-center gap-2">
        <button className="btn btn-primary" onClick={addRole}><Plus size={13} /> Role</button>
        <button className="btn" onClick={addTeam}><Users size={13} /> Sub-team</button>
        {shared.length > 0 && (
          <select className="select w-52" value="" onChange={(e) => e.target.value && addShared(e.target.value)}>
            <option value="">+ standing agent…</option>
            {shared.filter((a) => !t.roles.some((r) => r.ref === a.id)).map((a) => <option key={a.id} value={a.id}>{a.icon ?? ""} {a.label || a.id}</option>)}
          </select>
        )}
        <span className="mx-1 text-ink-3">|</span>
        <span className="text-[11px] text-ink-3">drag a line to:</span>
        <button className={clsx("chip", drawMode === "channel" && "border-run text-ink")} onClick={() => setDrawMode("channel")}>open a channel</button>
        <button className={clsx("chip", drawMode === "reports_to" && "border-ink-3 text-ink")} onClick={() => setDrawMode("reports_to")}>set reports-to</button>
        <span className="mx-1 text-ink-3">|</span>
        <button className="btn" onClick={relayout} title="Tidy up"><Sparkles size={12} /> tidy</button>
      </div>
      <div className="absolute bottom-3 left-3 rounded bg-panel/80 px-2 py-1 text-[10.5px] text-ink-3">
        drag a role into a box to make it a member · lines: <span style={{ color: KIND_COLOR.consult }}>consult</span> <span style={{ color: KIND_COLOR.delegate }}>delegate</span> <span style={{ color: KIND_COLOR.report }}>report</span> <span style={{ color: KIND_COLOR.broadcast }}>broadcast</span> · solid grey = reports to
      </div>

      {pendingEdge && (
        <div className="absolute left-1/2 top-16 z-10 -translate-x-1/2">
          <div className="panel p-3 text-[12px]">
            <div className="mb-2">Channel <b>{pendingEdge.from}</b> → <b>{pendingEdge.to}</b>{t.teams.some((s) => s.id === pendingEdge.from || s.id === pendingEdge.to) ? <span className="text-ink-3"> (sub-teams talk through their leads)</span> : null}</div>
            <div className="flex flex-wrap gap-1">
              {(["consult", "delegate", "report", "broadcast"] as const).map((k) => (
                <button key={k} className="chip" style={{ borderColor: KIND_COLOR[k], color: KIND_COLOR[k] }} onClick={() => addChannel(k, k === "consult")}>{k}{k === "consult" ? " (both ways)" : ""}</button>
              ))}
              <button className="chip" onClick={() => addChannel("consult", false)}>consult (one way)</button>
              <button className="chip" onClick={() => setPendingEdge(null)}>cancel</button>
            </div>
            <div className="mt-1 text-[10.5px] text-ink-3">consult = questions, answered · delegate = hand over tasks · report = status upward · broadcast = announce</div>
          </div>
        </div>
      )}
    </div>
  );
}
