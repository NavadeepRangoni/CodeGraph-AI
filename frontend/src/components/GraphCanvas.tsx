import {
  Background, Controls, MarkerType, MiniMap, ReactFlow, useNodesState, type Edge,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useMemo } from "react";
import type { Status } from "../types/api";
import { positions, type Link, type Visible } from "../utils/graphView";
import GraphNode, { type CodeNode } from "./GraphNode";

const NODE_TYPES = { code: GraphNode };
const LINE: Record<Status, { stroke: string; dash?: string }> = {
  VERIFIED: { stroke: "#34d399" },
  INFERRED: { stroke: "#fbbf24", dash: "8 5" },
  UNRESOLVED: { stroke: "#fb7185", dash: "2 4" },
};

interface Props {
  visible: Visible;
  selectedNode: string | null;
  selectedLink: string | null;
  onNode: (id: string) => void;
  onLink: (link: Link) => void;
  onClear: () => void;
}

function Canvas({ visible, selectedNode, selectedLink, onNode, onLink, onClear }: Props) {
  const initial = useMemo<CodeNode[]>(() => {
    const placed = positions(visible);
    return visible.nodes.map((node) => ({
      id: node.id,
      type: "code",
      position: placed.get(node.id)!,
      data: {
        label: node.label, type: node.type, path: node.path,
        vertical: visible.vertical, dim: false, active: false,
      },
    }));
  }, [visible]);
  // React Flow reports drags here, so moved nodes stay where you put them.
  const [nodes, , onNodesChange] = useNodesState(initial);

  // Selecting something highlights it and its direct neighbours.
  const near = new Set<string>();
  for (const link of visible.links) {
    if (link.id === selectedLink || link.source === selectedNode || link.target === selectedNode) {
      near.add(link.source).add(link.target);
    }
  }
  if (selectedNode && visible.nodes.some((n) => n.id === selectedNode)) near.add(selectedNode);
  const focusing = near.size > 0;

  const shownNodes = nodes.map((node) => ({
    ...node,
    data: { ...node.data, dim: focusing && !near.has(node.id), active: node.id === selectedNode },
  }));
  const edges: Edge[] = visible.links.map((link) => {
    const active = link.id === selectedLink
      || link.source === selectedNode || link.target === selectedNode;
    const { stroke, dash } = LINE[link.status];
    return {
      id: link.id,
      source: link.source,
      target: link.target,
      label: !focusing || active || visible.links.length < 40 ? link.label : undefined,
      style: {
        stroke, strokeDasharray: dash, strokeWidth: active ? 3 : 1.5,
        opacity: focusing && !active ? 0.15 : 1,
      },
      markerEnd: { type: MarkerType.ArrowClosed, color: stroke },
    };
  });

  return (
    <ReactFlow
      nodes={shownNodes}
      edges={edges}
      nodeTypes={NODE_TYPES}
      onNodesChange={onNodesChange}
      onNodeClick={(_, node) => onNode(node.id)}
      onEdgeClick={(_, edge) => {
        const link = visible.links.find((item) => item.id === edge.id);
        if (link) onLink(link);
      }}
      onPaneClick={onClear}
      nodesConnectable={false}
      deleteKeyCode={null}
      minZoom={0.05}
      colorMode="dark"
      fitView
      fitViewOptions={{ maxZoom: 1.2 }}
    >
      <Background />
      <Controls showInteractive={false} />
      <MiniMap pannable zoomable />
    </ReactFlow>
  );
}

/** A new set of nodes gets a fresh canvas, laid out and fitted to the screen. */
export default function GraphCanvas(props: Props) {
  const key = [props.visible.vertical, ...props.visible.nodes.map((node) => node.id)].join("|");
  return <Canvas key={key} {...props} />;
}
