import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import { NODE_HEIGHT, NODE_WIDTH } from "../utils/graphView";

export type CodeNode = Node<
  { label: string; type: string; path: string | null;
    vertical: boolean; dim: boolean; active: boolean },
  "code"
>;

const BORDER: Record<string, string> = {
  file: "border-sky-500", function: "border-violet-400", class: "border-fuchsia-400",
  api_endpoint: "border-amber-400", database: "border-emerald-400",
  ml_model: "border-lime-400", external: "border-slate-500", unresolved: "border-rose-500",
};

export default function GraphNode({ data }: NodeProps<CodeNode>) {
  return (
    <div
      className={`flex flex-col justify-center rounded-md border-2 bg-slate-900 px-2 ${BORDER[data.type] ?? "border-slate-500"} ${data.dim ? "opacity-30" : ""} ${data.active ? "ring-2 ring-white" : ""}`}
      style={{ width: NODE_WIDTH, height: NODE_HEIGHT }}
      title={data.path ?? data.label}
    >
      <Handle type="target" position={data.vertical ? Position.Top : Position.Left} />
      <span className="truncate text-sm font-medium text-slate-100">{data.label}</span>
      <span className="truncate text-[10px] text-slate-400">
        {data.type.replace("_", " ")}{data.path ? ` · ${data.path.split("/").pop()}` : ""}
      </span>
      <Handle type="source" position={data.vertical ? Position.Bottom : Position.Right} />
    </div>
  );
}
