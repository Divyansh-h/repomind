import { useMemo } from "react";
import {
  Background,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlow,
  type Edge,
  type Node,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import type { ArchitectureComponentItem } from "../../types/repomind";

interface ArchitectureFlowDiagramProps {
  components: ArchitectureComponentItem[];
  selectedComponentName: string | null;
  onSelectComponent: (component: ArchitectureComponentItem) => void;
}

const LAYER_ORDER = [
  "frontend",
  "ui",
  "api",
  "routing",
  "controller",
  "backend",
  "core",
  "service",
  "agent",
  "rag",
  "data",
  "database",
  "storage",
  "config",
  "testing",
];

function getLayerRank(layer: string): number {
  const normalized = layer.toLowerCase();
  const idx = LAYER_ORDER.findIndex((key) => normalized.includes(key));
  return idx === -1 ? LAYER_ORDER.length : idx;
}

export function deriveComponentRelationships(
  components: ArchitectureComponentItem[]
): Array<{ source: string; target: string; label: string }> {
  const relationships: Array<{ source: string; target: string; label: string }> = [];
  const seen = new Set<string>();

  // 1. Direct shared-file relationships between actual components
  for (let i = 0; i < components.length; i++) {
    for (let j = i + 1; j < components.length; j++) {
      const a = components[i];
      const b = components[j];
      const bFiles = new Set(b.file_paths);
      const shared = a.file_paths.filter((fp) => bFiles.has(fp));
      if (shared.length > 0) {
        const [first, second] =
          getLayerRank(a.layer) <= getLayerRank(b.layer) ? [a, b] : [b, a];
        const key = `${first.name}->${second.name}`;
        if (!seen.has(key)) {
          seen.add(key);
          relationships.push({
            source: first.name,
            target: second.name,
            label: `${shared.length} shared file${shared.length > 1 ? "s" : ""}`,
          });
        }
      }
    }
  }

  // 2. Adjacent layer flow between actual detected tiers
  const sortedTiers = Array.from(
    new Set(components.map((c) => getLayerRank(c.layer)))
  ).sort((a, b) => a - b);

  for (let t = 0; t < sortedTiers.length - 1; t++) {
    const currentTier = sortedTiers[t];
    const nextTier = sortedTiers[t + 1];
    const sources = components.filter((c) => getLayerRank(c.layer) === currentTier);
    const targets = components.filter((c) => getLayerRank(c.layer) === nextTier);

    for (const src of sources) {
      for (const tgt of targets) {
        const key = `${src.name}->${tgt.name}`;
        if (!seen.has(key)) {
          seen.add(key);
          relationships.push({
            source: src.name,
            target: tgt.name,
            label: `${src.layer} → ${tgt.layer}`,
          });
        }
      }
    }
  }

  return relationships;
}

export function ArchitectureFlowDiagram({
  components,
  selectedComponentName,
  onSelectComponent,
}: ArchitectureFlowDiagramProps) {
  const { nodes, edges } = useMemo(() => {
    const byTier = new Map<number, ArchitectureComponentItem[]>();
    for (const comp of components) {
      const rank = getLayerRank(comp.layer);
      const list = byTier.get(rank) ?? [];
      list.push(comp);
      byTier.set(rank, list);
    }

    const sortedRanks = Array.from(byTier.keys()).sort((a, b) => a - b);
    const builtNodes: Node[] = [];

    sortedRanks.forEach((rank, tierIdx) => {
      const tierComps = byTier.get(rank) ?? [];
      tierComps.forEach((comp, colIdx) => {
        const isSelected = comp.name === selectedComponentName;
        builtNodes.push({
          id: comp.name,
          position: {
            x: colIdx * 280 + 40,
            y: tierIdx * 155 + 30,
          },
          data: {
            label: (
              <div className="space-y-1 text-left">
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-xs font-semibold text-zinc-100">
                    {comp.name}
                  </span>
                  <span className="rounded bg-zinc-800 px-1.5 py-0.5 font-mono text-[10px] text-indigo-300">
                    {comp.layer}
                  </span>
                </div>
                <p className="line-clamp-2 text-[11px] leading-snug text-zinc-400">
                  {comp.responsibility}
                </p>
                <div className="font-mono text-[10px] text-zinc-500">
                  {comp.file_paths.length}{" "}
                  {comp.file_paths.length === 1 ? "file" : "files"}
                </div>
              </div>
            ),
          },
          style: {
            width: 245,
            borderRadius: 12,
            padding: 12,
            background: isSelected ? "#1e1b4b" : "#18181b",
            border: isSelected ? "1.5px solid #6366f1" : "1px solid #27272a",
            color: "#f4f4f5",
            cursor: "pointer",
          },
        });
      });
    });

    const rels = deriveComponentRelationships(components);
    const builtEdges: Edge[] = rels.map((rel, idx) => ({
      id: `edge-${idx}-${rel.source}-${rel.target}`,
      source: rel.source,
      target: rel.target,
      label: rel.label,
      animated: false,
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color: "#6366f1",
      },
      style: {
        stroke: "#6366f1",
        strokeWidth: 1.5,
      },
      labelStyle: {
        fill: "#a1a1aa",
        fontSize: 10,
      },
      labelBgStyle: {
        fill: "#09090b",
        fillOpacity: 0.85,
      },
    }));

    return { nodes: builtNodes, edges: builtEdges };
  }, [components, selectedComponentName]);

  return (
    <div className="h-[440px] w-full overflow-hidden rounded-xl border border-zinc-800 bg-zinc-950">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        fitView
        onNodeClick={(_event, node) => {
          const found = components.find((c) => c.name === node.id);
          if (found) onSelectComponent(found);
        }}
        proOptions={{ hideAttribution: true }}
      >
        <Background color="#27272a" gap={18} />
        <Controls className="!border-zinc-800 !bg-zinc-900 !text-zinc-200 [&>button]:!border-zinc-800 [&>button]:!bg-zinc-900 [&>button]:!fill-zinc-300" />
        <MiniMap
          nodeColor="#6366f1"
          maskColor="rgba(9, 9, 11, 0.75)"
          className="!border-zinc-800 !bg-zinc-900"
        />
      </ReactFlow>
    </div>
  );
}
