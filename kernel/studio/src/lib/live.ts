// Live event subscription with backfill + reconnect. One hook per run view;
// the fleet view subscribes to "*". Events are kept in seq order and de-duped
// by id so a reconnect that replays the tail never double-counts.

import { useEffect, useRef, useState } from "react";
import type { SwarmEvent } from "./api";
import { wsUrl } from "./api";

const MAX_EVENTS = 20000;

export function useRunEvents(runId: string | undefined, opts: { includeDebug?: boolean } = {}) {
  const [events, setEvents] = useState<SwarmEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const seen = useRef<Set<string>>(new Set());
  const lastSeq = useRef(0);

  useEffect(() => {
    if (!runId) return;
    seen.current = new Set();
    lastSeq.current = 0;
    setEvents([]);
    let ws: WebSocket | null = null;
    let closed = false;
    let retry = 500;

    const connect = () => {
      ws = new WebSocket(wsUrl(`/ws/runs/${runId}?after=${lastSeq.current}`));
      ws.onopen = () => {
        setConnected(true);
        retry = 500;
      };
      ws.onmessage = (m) => {
        const e = JSON.parse(m.data) as SwarmEvent & { kind: string; last_seq?: number };
        if (e.kind === "sync") return;
        if (!e.id || seen.current.has(e.id)) return;
        if (!opts.includeDebug && e.level === "debug" && e.kind !== "board.updated") return;
        seen.current.add(e.id);
        if (e.seq > lastSeq.current) lastSeq.current = e.seq;
        setEvents((prev) => {
          const next = prev.length >= MAX_EVENTS ? prev.slice(prev.length - MAX_EVENTS + 1) : prev.slice();
          next.push(e);
          return next;
        });
      };
      ws.onclose = () => {
        setConnected(false);
        if (!closed) {
          setTimeout(connect, retry);
          retry = Math.min(retry * 2, 10000);
        }
      };
      ws.onerror = () => ws?.close();
    };
    connect();
    return () => {
      closed = true;
      ws?.close();
    };
  }, [runId, opts.includeDebug]);

  return { events, connected };
}

export function useSwarmFeed() {
  const [events, setEvents] = useState<SwarmEvent[]>([]);
  const [connected, setConnected] = useState(false);
  useEffect(() => {
    let ws: WebSocket | null = null;
    let closed = false;
    let retry = 500;
    const connect = () => {
      ws = new WebSocket(wsUrl("/ws/swarm"));
      ws.onopen = () => {
        setConnected(true);
        retry = 500;
      };
      ws.onmessage = (m) => {
        const e = JSON.parse(m.data) as SwarmEvent;
        if (e.level === "debug") return;
        setEvents((prev) => [...prev.slice(-2000), e]);
      };
      ws.onclose = () => {
        setConnected(false);
        if (!closed) {
          setTimeout(connect, retry);
          retry = Math.min(retry * 2, 10000);
        }
      };
      ws.onerror = () => ws?.close();
    };
    connect();
    return () => {
      closed = true;
      ws?.close();
    };
  }, []);
  return { events, connected };
}
