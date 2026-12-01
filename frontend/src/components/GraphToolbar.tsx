import { useState } from "react";
import type { Graph, Status } from "../types/api";
import { searchNodes, type Filters, type View, type Visible } from "../utils/graphView";
import { QUIET_BUTTON } from "./ui";

const STATUSES: Status[] = ["VERIFIED", "INFERRED", "UNRESOLVED"];

interface Props {
  graph: Graph;
  view: View;
  visible: Visible;
  filters: Filters;
  onView: (view: View) => void;
  onFilters: (filters: Filters) => void;
  onFound: (id: string) => void;
}

function toggled<T>(set: ReadonlySet<T>, value: T): Set<T> {
  const copy = new Set(set);
  if (!copy.delete(value)) copy.add(value);
  return copy;
}

export default function GraphToolbar({ graph, view, visible, filters, onView, onFilters, onFound }: Props) {
  const [text, setText] = useState("");
  const results = searchNodes(graph, text);
  const types = [...new Set(graph.edges.map((e) => e.type))]
    .filter((type) => type !== "CONTAINS" && type !== "DEFINES").sort();

  return (
    <div className="relative flex flex-wrap items-center gap-2 border-b border-slate-800 p-2 text-sm">
      {(["files", "code"] as const).map((kind) => (
        <button key={kind} aria-pressed={view.kind === kind}
          className={`${QUIET_BUTTON} ${view.kind === kind ? "bg-sky-800" : ""}`}
          onClick={() => onView({ kind })}>
          {kind === "files" ? "File level" : "Function level"}
        </button>
      ))}
      {view.kind === "path" && <span className="text-sky-300">{view.title}</span>}
      {view.kind === "focus" && <span className="text-sky-300">Neighbours</span>}
      <input
        type="search" aria-label="Search the graph" placeholder="Search names or paths"
        className="w-52 rounded border border-slate-600 bg-slate-950 px-2 py-1"
        value={text} onChange={(e) => setText(e.target.value)}
      />
      {view.kind !== "path" && (
        <details className="relative">
          <summary className={`${QUIET_BUTTON} cursor-pointer list-none`}>Filters</summary>
          <div className="absolute z-20 mt-1 w-60 space-y-1 rounded border border-slate-600 bg-slate-900 p-3 shadow-xl">
            {STATUSES.map((status) => (
              <label key={status} className="flex gap-2">
                <input type="checkbox" checked={filters.statuses.has(status)}
                  onChange={() => onFilters({ ...filters, statuses: toggled(filters.statuses, status) })} />
                {status}
              </label>
            ))}
            <hr className="border-slate-700" />
            {types.map((type) => (
              <label key={type} className="flex gap-2">
                <input type="checkbox" checked={!filters.hiddenTypes.has(type)}
                  onChange={() => onFilters({ ...filters, hiddenTypes: toggled(filters.hiddenTypes, type) })} />
                {type}
              </label>
            ))}
            <hr className="border-slate-700" />
            <label className="flex gap-2">
              <input type="checkbox" checked={filters.libraries}
                onChange={() => onFilters({ ...filters, libraries: !filters.libraries })} />
              External libraries
            </label>
          </div>
        </details>
      )}
      <span className="ml-auto text-xs text-slate-400">
        {visible.nodes.length} nodes, {visible.links.length} lines
        {visible.hidden > 0 && ` (${visible.hidden} more not drawn: search or show neighbours)`}
        {" · "}<span className="text-emerald-300">solid verified</span>,{" "}
        <span className="text-amber-300">dashed inferred</span>,{" "}
        <span className="text-rose-300">dotted unresolved</span>
      </span>
      {results.length > 0 && (
        <ul aria-label="Search results" className="absolute left-2 top-full z-20 max-h-72 w-96 overflow-auto rounded border border-slate-600 bg-slate-900 shadow-xl">
          {results.map((node) => (
            <li key={node.id}>
              <button className="block w-full truncate px-2 py-1 text-left hover:bg-slate-800"
                onClick={() => { setText(""); onFound(node.id); }}>
                {node.label} <span className="text-xs text-slate-400">{node.type} {node.path}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
