import { useState } from "react";
import type { TreeNode } from "../types/api";

interface Props {
  node: TreeNode;
  selected: string | null;
  onSelect: (path: string) => void;
  depth?: number;
}

export default function FileExplorer({ node, selected, onSelect, depth = 0 }: Props) {
  const [open, setOpen] = useState(depth < 2);
  const folder = node.type === "folder";
  return (
    <div>
      <button
        className={`flex w-full items-center gap-1 truncate rounded px-1 py-0.5 text-left text-sm hover:bg-slate-800 ${selected === node.path && !folder ? "bg-sky-900" : ""}`}
        style={{ paddingLeft: depth * 12 + 4 }}
        aria-expanded={folder ? open : undefined}
        title={node.path || node.name}
        onClick={() => (folder ? setOpen(!open) : onSelect(node.path))}
      >
        <span aria-hidden className="w-3 text-slate-500">{folder ? (open ? "▾" : "▸") : ""}</span>
        <span className={`truncate ${folder ? "font-medium" : ""}`}>{node.name}</span>
      </button>
      {folder && open && node.children.map((child) => (
        <FileExplorer key={child.path} node={child} selected={selected} onSelect={onSelect} depth={depth + 1} />
      ))}
    </div>
  );
}
