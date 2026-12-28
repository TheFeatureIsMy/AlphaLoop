import { useEffect, useMemo, useRef, useState } from "react";
import { RotateCcw, Search, ZoomIn, ZoomOut } from "lucide-react";
import type { RagGraphResponse } from "@/lib/hooks";
import { useTheme } from "@/theme/ThemeProvider";
import { cn } from "@/lib/utils";

interface SimNode {
  id: string;
  type: "document" | "symbol" | "concept";
  docId?: number;
  folder?: string;
  label: string;
  meta?: string;
  x: number;
  y: number;
  vx: number;
  vy: number;
  radius: number;
  degree: number;
}

interface SimEdge {
  source: string;
  target: string;
  relation: string;
}

export interface ObsidianGraphCanvasProps {
  graph?: RagGraphResponse;
  focusDocId?: number | string | null;
  compact?: boolean;
  height?: number;
  onSelectDoc?: (docId: number) => void;
}

function hashSeed(str: string): number {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0) / 4294967295;
}

export function ObsidianGraphCanvas({
  graph,
  focusDocId = null,
  compact = false,
  height = 560,
  onSelectDoc,
}: ObsidianGraphCanvasProps) {
  const { isDark } = useTheme();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  const [filterQuery, setFilterQuery] = useState("");
  const [showSymbols, setShowSymbols] = useState(true);
  const [showConcepts, setShowConcepts] = useState(true);
  const [simTick, setSimTick] = useState(0);
  const [hoveredInfo, setHoveredInfo] = useState<{ label: string; meta?: string; type: string } | null>(null);

  const transformRef = useRef({ x: 0, y: 0, k: 1 });
  const nodesRef = useRef<SimNode[]>([]);
  const edgesRef = useRef<SimEdge[]>([]);
  const hoveredIdRef = useRef<string | null>(null);
  const dragNodeRef = useRef<SimNode | null>(null);
  const dragMovedRef = useRef(false);
  const panningRef = useRef<{ startX: number; startY: number; origX: number; origY: number } | null>(null);

  // Filter graph (full graph or 1-hop local graph around focusDocId)
  const filtered = useMemo(() => {
    const rawNodes = graph?.nodes ?? [];
    const rawEdges = graph?.edges ?? [];
    if (rawNodes.length === 0) return { nodes: [] as RagGraphResponse["nodes"], edges: [] as RagGraphResponse["edges"] };

    const q = filterQuery.trim().toLowerCase();
    let keepIds: Set<string>;

    if (compact && focusDocId != null) {
      const centerId = `doc:${focusDocId}`;
      keepIds = new Set<string>([centerId]);
      for (const e of rawEdges) {
        if (e.source === centerId) keepIds.add(e.target);
        else if (e.target === centerId) keepIds.add(e.source);
      }
      // Also include 2nd-hop documents sharing a symbol/wikilink with center (max 14 nodes for clarity)
      const firstHop = new Set(keepIds);
      for (const e of rawEdges) {
        if (keepIds.size >= 16) break;
        if (firstHop.has(e.source) && e.target.startsWith("doc:")) keepIds.add(e.target);
        if (firstHop.has(e.target) && e.source.startsWith("doc:")) keepIds.add(e.source);
      }
    } else {
      keepIds = new Set(
        rawNodes
          .filter((n) => {
            if (n.type === "symbol" && !showSymbols) return false;
            if (n.type === "concept" && !showConcepts) return false;
            if (q && !n.label.toLowerCase().includes(q) && !(n.filename || "").toLowerCase().includes(q)) {
              return false;
            }
            return true;
          })
          .map((n) => n.id)
      );
      if (q) {
        // Keep immediate neighbors of matched nodes so graph context stays intact
        for (const e of rawEdges) {
          if (keepIds.has(e.source)) keepIds.add(e.target);
          else if (keepIds.has(e.target)) keepIds.add(e.source);
        }
      }
    }

    const nodes = rawNodes.filter((n) => keepIds.has(n.id));
    const finalIds = new Set(nodes.map((n) => n.id));
    const edges = rawEdges.filter((e) => finalIds.has(e.source) && finalIds.has(e.target));
    return { nodes, edges };
  }, [graph, compact, focusDocId, filterQuery, showSymbols, showConcepts]);

  // Initialize simulation nodes & edges
  useEffect(() => {
    const deg = new Map<string, number>();
    for (const e of filtered.edges) {
      deg.set(e.source, (deg.get(e.source) ?? 0) + 1);
      deg.set(e.target, (deg.get(e.target) ?? 0) + 1);
    }

    const spread = compact ? 72 : 165;
    nodesRef.current = filtered.nodes.map((n) => {
      const a = hashSeed(n.id) * Math.PI * 2;
      const r = (0.35 + hashSeed(`${n.id}:r`) * 0.65) * spread;
      const isCenter = compact && focusDocId != null && n.id === `doc:${focusDocId}`;
      const d = deg.get(n.id) ?? 0;
      const baseR = n.type === "document" ? 6.5 : n.type === "symbol" ? 5.5 : 4.5;
      return {
        id: n.id,
        type: n.type,
        docId: n.doc_id,
        folder: n.folder,
        label: n.label,
        meta: n.meta,
        x: isCenter ? 0 : Math.cos(a) * r,
        y: isCenter ? 0 : Math.sin(a) * r,
        vx: 0,
        vy: 0,
        radius: Math.min(13, baseR + Math.sqrt(d) * 1.35 + (isCenter ? 2.5 : 0)),
        degree: d,
      };
    });
    edgesRef.current = filtered.edges.map((e) => ({
      source: e.source,
      target: e.target,
      relation: e.relation,
    }));
    transformRef.current = { x: 0, y: 0, k: 1 };
  }, [filtered, compact, focusDocId, simTick]);

  // Physics + Canvas render loop
  useEffect(() => {
    const canvas = canvasRef.current;
    const container = containerRef.current;
    if (!canvas || !container) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let rafId = 0;
    let alpha = 1.0;

    const palette = isDark
      ? {
          bg: "#0b0d12",
          dotGrid: "rgba(148, 163, 184, 0.08)",
          research: "#c8ff2e",
          note: "#a78bfa",
          upload: "#38bdf8",
          symbol: "#00d084",
          concept: "#f5b841",
          edgeBase: "rgba(148, 163, 184, 0.18)",
          edgeWikilink: "rgba(200, 255, 46, 0.52)",
          edgeSymbol: "rgba(0, 208, 132, 0.36)",
          label: "rgba(226, 232, 240, 0.85)",
          labelDim: "rgba(148, 163, 184, 0.18)",
          ring: "#ffffff",
        }
      : {
          bg: "#f8fafc",
          dotGrid: "rgba(15, 23, 42, 0.06)",
          research: "#4f46e5",
          note: "#7c3aed",
          upload: "#0284c7",
          symbol: "#059669",
          concept: "#d97706",
          edgeBase: "rgba(15, 23, 42, 0.14)",
          edgeWikilink: "rgba(79, 70, 229, 0.55)",
          edgeSymbol: "rgba(5, 150, 105, 0.38)",
          label: "rgba(15, 23, 42, 0.88)",
          labelDim: "rgba(100, 116, 139, 0.22)",
          ring: "#0f172a",
        };

    const nodeColor = (n: SimNode) => {
      if (n.type === "symbol") return palette.symbol;
      if (n.type === "concept") return palette.concept;
      if (n.folder === "research") return palette.research;
      if (n.folder === "uploads") return palette.upload;
      return palette.note;
    };

    const resize = () => {
      const rect = container.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.max(1, Math.floor(rect.width * dpr));
      canvas.height = Math.max(1, Math.floor(height * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(container);

    const step = () => {
      const nodes = nodesRef.current;
      const edges = edgesRef.current;
      const byId = new Map<string, SimNode>();
      for (const n of nodes) byId.set(n.id, n);

      if (alpha > 0.015 || dragNodeRef.current) {
        const repulsion = compact ? 1500 : 3400;
        const linkDist = compact ? 58 : 108;
        const gravity = compact ? 0.025 : 0.012;

        // Repulsion
        for (let i = 0; i < nodes.length; i++) {
          const a = nodes[i];
          for (let j = i + 1; j < nodes.length; j++) {
            const b = nodes[j];
            let dx = b.x - a.x;
            let dy = b.y - a.y;
            const distSq = dx * dx + dy * dy + 16;
            const dist = Math.sqrt(distSq);
            const force = (repulsion / distSq) * alpha;
            dx = (dx / dist) * force;
            dy = (dy / dist) * force;
            a.vx -= dx;
            a.vy -= dy;
            b.vx += dx;
            b.vy += dy;
          }
        }

        // Spring attraction along edges
        for (const e of edges) {
          const a = byId.get(e.source);
          const b = byId.get(e.target);
          if (!a || !b) continue;
          const dx = b.x - a.x;
          const dy = b.y - a.y;
          const dist = Math.sqrt(dx * dx + dy * dy) || 1;
          const strength = e.relation === "双向链接" ? 0.07 : 0.04;
          const diff = (dist - linkDist) * strength * alpha;
          const fx = (dx / dist) * diff;
          const fy = (dy / dist) * diff;
          a.vx += fx;
          a.vy += fy;
          b.vx -= fx;
          b.vy -= fy;
        }

        // Center gravity + velocity integration
        for (const n of nodes) {
          if (dragNodeRef.current && dragNodeRef.current.id === n.id) {
            n.vx = 0;
            n.vy = 0;
            continue;
          }
          n.vx += -n.x * gravity * alpha;
          n.vy += -n.y * gravity * alpha;
          n.vx *= 0.84;
          n.vy *= 0.84;
          n.x += n.vx;
          n.y += n.vy;
        }
        alpha *= 0.992;
      }

      // Draw frame
      const rect = container.getBoundingClientRect();
      const w = rect.width;
      const h = height;
      const { x: tx, y: ty, k } = transformRef.current;

      ctx.fillStyle = palette.bg;
      ctx.fillRect(0, 0, w, h);

      // Subtle Obsidian starfield dot grid
      const gridStep = Math.max(18, 28 * k);
      const offX = ((w / 2 + tx) % gridStep + gridStep) % gridStep;
      const offY = ((h / 2 + ty) % gridStep + gridStep) % gridStep;
      ctx.fillStyle = palette.dotGrid;
      for (let gx = offX; gx < w; gx += gridStep) {
        for (let gy = offY; gy < h; gy += gridStep) {
          ctx.fillRect(gx, gy, 1.2, 1.2);
        }
      }

      const hoveredId = hoveredIdRef.current;
      const neighbors = new Set<string>();
      if (hoveredId) {
        neighbors.add(hoveredId);
        for (const e of edges) {
          if (e.source === hoveredId) neighbors.add(e.target);
          else if (e.target === hoveredId) neighbors.add(e.source);
        }
      }

      ctx.save();
      ctx.translate(w / 2 + tx, h / 2 + ty);
      ctx.scale(k, k);

      // Edges
      for (const e of edges) {
        const a = byId.get(e.source);
        const b = byId.get(e.target);
        if (!a || !b) continue;
        const isHighlighted = hoveredId && (e.source === hoveredId || e.target === hoveredId);
        const isDimmed = hoveredId && !isHighlighted;

        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        ctx.globalAlpha = isDimmed ? 0.08 : isHighlighted ? 0.95 : 0.7;
        ctx.lineWidth = (isHighlighted ? 1.8 : e.relation === "双向链接" ? 1.4 : 1.0) / Math.max(0.6, Math.sqrt(k));
        ctx.strokeStyle =
          e.relation === "双向链接"
            ? palette.edgeWikilink
            : e.relation === "覆盖标的"
            ? palette.edgeSymbol
            : palette.edgeBase;
        ctx.stroke();
      }
      ctx.globalAlpha = 1;

      // Nodes & Labels
      const activeDocNodeId = focusDocId != null ? `doc:${focusDocId}` : null;
      for (const n of nodes) {
        const isHovered = hoveredId === n.id;
        const isFocus = activeDocNodeId === n.id;
        const isNeighbor = hoveredId ? neighbors.has(n.id) : true;
        const col = nodeColor(n);

        // Glow halo for hovered / active / high-degree document nodes
        if ((isHovered || isFocus) && isNeighbor) {
          ctx.beginPath();
          ctx.arc(n.x, n.y, n.radius + 7, 0, Math.PI * 2);
          ctx.fillStyle = col;
          ctx.globalAlpha = 0.2;
          ctx.fill();
        }

        ctx.beginPath();
        ctx.arc(n.x, n.y, n.radius, 0, Math.PI * 2);
        ctx.fillStyle = col;
        ctx.globalAlpha = isNeighbor ? 1 : 0.16;
        ctx.fill();

        if (isFocus || isHovered) {
          ctx.lineWidth = 1.6 / Math.max(0.7, k);
          ctx.strokeStyle = palette.ring;
          ctx.stroke();
        }

        // Labels: show always for hovered/focus/neighbors or zoomed-in docs
        const showLabel =
          isHovered ||
          isFocus ||
          (hoveredId && isNeighbor) ||
          (!hoveredId && (compact || k >= 0.85 || n.type === "document" || n.degree >= 2));

        if (showLabel) {
          const fontSize = (isHovered || isFocus ? 11.5 : compact ? 10 : 10.5) / Math.max(0.75, Math.min(1.4, k));
          ctx.font = `${isHovered || isFocus ? "600" : "500"} ${fontSize}px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif`;
          ctx.textAlign = "center";
          ctx.textBaseline = "top";
          ctx.fillStyle = isNeighbor ? palette.label : palette.labelDim;
          ctx.globalAlpha = isNeighbor ? 1 : 0.25;
          const shortLbl = n.label.length > (compact ? 14 : 20) ? `${n.label.slice(0, compact ? 14 : 20)}…` : n.label;
          ctx.fillText(shortLbl, n.x, n.y + n.radius + 4);
        }
      }

      ctx.restore();
      rafId = window.requestAnimationFrame(step);
    };

    rafId = window.requestAnimationFrame(step);
    return () => {
      window.cancelAnimationFrame(rafId);
      ro.disconnect();
    };
  }, [isDark, height, compact, focusDocId, filtered, simTick]);

  // Pointer helpers
  const screenToWorld = (clientX: number, clientY: number) => {
    const canvas = canvasRef.current;
    if (!canvas) return { wx: 0, wy: 0 };
    const rect = canvas.getBoundingClientRect();
    const sx = clientX - rect.left;
    const sy = clientY - rect.top;
    const { x: tx, y: ty, k } = transformRef.current;
    return {
      wx: (sx - rect.width / 2 - tx) / k,
      wy: (sy - height / 2 - ty) / k,
    };
  };

  const hitTestNode = (wx: number, wy: number): SimNode | null => {
    const nodes = nodesRef.current;
    for (let i = nodes.length - 1; i >= 0; i--) {
      const n = nodes[i];
      const dx = wx - n.x;
      const dy = wy - n.y;
      const hitR = n.radius + 6;
      if (dx * dx + dy * dy <= hitR * hitR) return n;
    }
    return null;
  };

  return (
    <div ref={containerRef} className="relative w-full overflow-hidden rounded-xl border border-border bg-bg select-none">
      {/* Top Floating Controls (Full Graph Mode) */}
      {!compact && (
        <div className="pointer-events-none absolute top-3 right-3 left-3 z-10 flex flex-wrap items-center justify-between gap-2">
          <div className="pointer-events-auto flex flex-wrap items-center gap-1.5 rounded-xl border border-border bg-card/88 px-2.5 py-1.5 backdrop-blur-md">
            <Search className="size-3.5 text-text-3" />
            <input
              value={filterQuery}
              onChange={(e) => setFilterQuery(e.target.value)}
              placeholder="过滤节点 / 标的 / 主题…"
              className="w-40 bg-transparent text-[12px] text-text placeholder:text-text-3 focus:outline-none sm:w-52"
            />
            <span className="h-3.5 w-px bg-border" />
            <button
              type="button"
              onClick={() => setShowSymbols((v) => !v)}
              className={cn(
                "rounded-md px-2 py-0.5 text-[11px] font-medium transition",
                showSymbols ? "bg-bull-soft text-bull" : "text-text-3 hover:text-text-2"
              )}
            >
              标的
            </button>
            <button
              type="button"
              onClick={() => setShowConcepts((v) => !v)}
              className={cn(
                "rounded-md px-2 py-0.5 text-[11px] font-medium transition",
                showConcepts ? "bg-warn/15 text-warn" : "text-text-3 hover:text-text-2"
              )}
            >
              主题词
            </button>
          </div>

          <div className="pointer-events-auto flex items-center gap-1 rounded-xl border border-border bg-card/88 p-1 backdrop-blur-md">
            <button
              type="button"
              onClick={() => {
                transformRef.current.k = Math.min(3, transformRef.current.k * 1.22);
              }}
              className="rounded-lg p-1.5 text-text-2 hover:bg-surface hover:text-text"
              title="放大"
            >
              <ZoomIn className="size-3.5" />
            </button>
            <button
              type="button"
              onClick={() => {
                transformRef.current.k = Math.max(0.35, transformRef.current.k / 1.22);
              }}
              className="rounded-lg p-1.5 text-text-2 hover:bg-surface hover:text-text"
              title="缩小"
            >
              <ZoomOut className="size-3.5" />
            </button>
            <button
              type="button"
              onClick={() => setSimTick((t) => t + 1)}
              className="rounded-lg p-1.5 text-text-2 hover:bg-surface hover:text-text"
              title="重置力导向布局"
            >
              <RotateCcw className="size-3.5" />
            </button>
          </div>
        </div>
      )}

      {/* Legend & Hover Readout */}
      <div className="pointer-events-none absolute right-3 bottom-2.5 left-3 z-10 flex flex-wrap items-center justify-between gap-2 text-[10.5px]">
        <div className="flex flex-wrap items-center gap-2.5 rounded-lg border border-border/70 bg-card/80 px-2.5 py-1 text-text-3 backdrop-blur-sm">
          <span className="inline-flex items-center gap-1">
            <span className="size-2 rounded-full bg-accent" /> 研报
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="size-2 rounded-full bg-[#a78bfa]" /> 笔记
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="size-2 rounded-full bg-bull" /> 标的
          </span>
          {!compact && (
            <span className="inline-flex items-center gap-1">
              <span className="size-2 rounded-full bg-warn" /> 主题
            </span>
          )}
        </div>
        {hoveredInfo && (
          <div className="rounded-lg border border-accent/40 bg-card/90 px-2.5 py-1 font-mono text-text backdrop-blur-sm">
            {hoveredInfo.label} {hoveredInfo.meta ? `· ${hoveredInfo.meta}` : ""}
          </div>
        )}
      </div>

      {filtered.nodes.length === 0 ? (
        <div style={{ height }} className="flex flex-col items-center justify-center text-center text-[12px] text-text-3">
          <span>暂无可关联的知识节点</span>
        </div>
      ) : (
        <canvas
          ref={canvasRef}
          style={{ height }}
          className="block w-full cursor-grab active:cursor-grabbing"
          onPointerDown={(e) => {
            (e.currentTarget as HTMLCanvasElement).setPointerCapture(e.pointerId);
            const { wx, wy } = screenToWorld(e.clientX, e.clientY);
            const hit = hitTestNode(wx, wy);
            dragMovedRef.current = false;
            if (hit) {
              dragNodeRef.current = hit;
            } else {
              panningRef.current = {
                startX: e.clientX,
                startY: e.clientY,
                origX: transformRef.current.x,
                origY: transformRef.current.y,
              };
            }
          }}
          onPointerMove={(e) => {
            const { wx, wy } = screenToWorld(e.clientX, e.clientY);
            if (dragNodeRef.current) {
              dragMovedRef.current = true;
              dragNodeRef.current.x = wx;
              dragNodeRef.current.y = wy;
              return;
            }
            if (panningRef.current) {
              dragMovedRef.current = true;
              transformRef.current.x = panningRef.current.origX + (e.clientX - panningRef.current.startX);
              transformRef.current.y = panningRef.current.origY + (e.clientY - panningRef.current.startY);
              return;
            }
            const hit = hitTestNode(wx, wy);
            hoveredIdRef.current = hit ? hit.id : null;
            setHoveredInfo(hit ? { label: hit.label, meta: hit.meta, type: hit.type } : null);
          }}
          onPointerUp={() => {
            if (dragNodeRef.current && !dragMovedRef.current) {
              const clicked = dragNodeRef.current;
              if (clicked.type === "document" && clicked.docId != null) {
                onSelectDoc?.(clicked.docId);
              }
            }
            dragNodeRef.current = null;
            panningRef.current = null;
          }}
          onPointerLeave={() => {
            hoveredIdRef.current = null;
            setHoveredInfo(null);
            dragNodeRef.current = null;
            panningRef.current = null;
          }}
          onWheel={(e) => {
            e.preventDefault();
            const factor = e.deltaY < 0 ? 1.1 : 0.9;
            transformRef.current.k = Math.max(0.35, Math.min(3.5, transformRef.current.k * factor));
          }}
        />
      )}
    </div>
  );
}
