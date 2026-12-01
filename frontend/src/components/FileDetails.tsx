import { useEffect, useState } from "react";
import { api, errorMessage, isNotFound } from "../services/projects";
import type { FileAnalysis, FileContent, Graph, GraphEdge, GraphNode } from "../types/api";
import { members } from "../utils/graphView";
import { BUTTON, CodeView, ErrorText, QUIET_BUTTON, Section, StatusBadge } from "./ui";

interface Props {
  projectId: string;
  graph: Graph;
  node: GraphNode;
  onNode: (id: string) => void;
  onEdge: (edge: GraphEdge) => void;
  onFocus: (id: string) => void;
  onFlow: (id: string) => void;
  onExplain: (id: string) => void;
  onImpact: (id: string) => void;
  connectFrom: GraphNode | null;
  onConnectFrom: (node: GraphNode) => void;
  onConnectTo: (id: string) => void;
}

const CODE_TYPES = new Set(["file", "function", "class", "api_endpoint"]);
const IMPACT_TYPES = new Set([...CODE_TYPES, "database", "ml_model", "external"]);

/** The stored text of a file, or why it could not be shown. */
export function useFile(projectId: string, path: string | null) {
  const [state, setState] = useState<{ path?: string; file?: FileContent; error?: string }>({});
  useEffect(() => {
    if (!path) return;
    let current = true;
    api.file(projectId, path).then(
      (file) => current && setState({ path, file }),
      (failure) => current && setState({ path, error: errorMessage(failure) }),
    );
    return () => { current = false; };
  }, [projectId, path]);
  // Never show the previous file while the next one loads.
  return state.path === path ? state : {};
}

function useAnalysis(projectId: string, path: string | null) {
  const [state, setState] = useState<{ path?: string; data?: FileAnalysis; error?: string }>({});
  useEffect(() => {
    if (!path) return;
    let current = true;
    api.fileAnalysis(projectId, path).then(
      (data) => current && setState({ path, data }),
      (failure) => current && setState({
        path,
        // Unsupported languages have no analysis; that is not a fault.
        error: isNotFound(failure) ? undefined : errorMessage(failure),
      }),
    );
    return () => { current = false; };
  }, [projectId, path]);
  return state.path === path ? state : {};
}

function Relations(
  { title, edges, end, names, onNode, onEdge }:
  { title: string; edges: GraphEdge[]; end: "source" | "target";
    names: Map<string, GraphNode>; onNode: (id: string) => void; onEdge: (e: GraphEdge) => void },
) {
  return (
    <Section title={`${title} (${edges.length})`}>
      <ul className="space-y-1">
        {edges.slice(0, 100).map((edge) => (
          <li key={edge.id} className="flex flex-wrap items-center gap-1 text-sm">
            <button className="text-slate-400 underline decoration-dotted" title="Show evidence" onClick={() => onEdge(edge)}>
              {edge.type}
            </button>
            <button className="text-sky-300 hover:underline" onClick={() => onNode(edge[end])}>
              {names.get(edge[end])?.label ?? edge[end]}
            </button>
            <StatusBadge status={edge.status} />
          </li>
        ))}
      </ul>
      {edges.length > 100 && <p className="text-xs text-slate-400">First 100 shown.</p>}
    </Section>
  );
}

export default function FileDetails(props: Props) {
  const { projectId, graph, node, onNode, onEdge } = props;
  const path = CODE_TYPES.has(node.type) ? node.path : null;
  const { file, error } = useFile(projectId, path);
  const analysis = useAnalysis(projectId, node.type === "file" ? path : null);

  const names = new Map(graph.nodes.map((item) => [item.id, item]));
  const inside = members(graph, node);
  const relations = graph.edges.filter((e) => e.type !== "CONTAINS" && e.type !== "DEFINES");
  const outgoing = relations.filter((e) => inside.has(e.source) && !inside.has(e.target));
  const incoming = relations.filter((e) => inside.has(e.target) && !inside.has(e.source));

  let first = 1;
  let text = file?.content;
  if (text !== undefined && node.type !== "file" && node.line) {
    first = Math.max(1, node.line - (node.type === "api_endpoint" ? 0 : 1));
    const last = node.end_line ?? node.line + 12;
    text = text.split("\n").slice(first - 1, last).join("\n");
  }
  const symbols = analysis.data?.symbols ?? [];
  const functions = symbols.filter((s) => s.kind === "function" || s.kind === "method");
  const classes = symbols.filter((s) => s.kind !== "function" && s.kind !== "method");

  return (
    <div className="space-y-3">
      <div>
        <h2 className="break-all font-semibold">{node.label}</h2>
        <p className="break-all text-xs text-slate-400">
          {node.type.replace("_", " ")}
          {node.path ? ` · ${node.path}` : ""}{node.line ? `:${node.line}` : ""}
          {node.language ? ` · ${node.language}` : ""}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        {CODE_TYPES.has(node.type) && (
          <button className={BUTTON} onClick={() => props.onExplain(node.id)}>Explain</button>
        )}
        <button className={QUIET_BUTTON} onClick={() => props.onFocus(node.id)}>Show neighbours</button>
        {(node.type === "function" || node.type === "api_endpoint") && (
          <button className={QUIET_BUTTON} onClick={() => props.onFlow(node.id)}>Show execution flow</button>
        )}
        {IMPACT_TYPES.has(node.type) && (
          <button className={QUIET_BUTTON} onClick={() => props.onImpact(node.id)}>Impact of changing this</button>
        )}
        <button className={QUIET_BUTTON} onClick={() => props.onConnectFrom(node)}>Connect from here</button>
        {props.connectFrom && props.connectFrom.id !== node.id && (
          <button className={BUTTON} onClick={() => props.onConnectTo(node.id)}>
            Explain link from {props.connectFrom.label}
          </button>
        )}
      </div>
      <ErrorText message={error ?? analysis.error ?? null} />
      {analysis.data && analysis.data.status !== "ok" && (
        <p className="text-sm text-amber-300">
          Analysis was {analysis.data.status}: {analysis.data.errors.join("; ")}
        </p>
      )}
      {analysis.data && (
        <>
          <Section title={`Functions (${functions.length})`}>
            <p className="break-words text-sm">
              {functions.map((s) => `${s.qualified_name} (line ${s.line})`).join(", ") || "None"}
            </p>
          </Section>
          <Section title={`Classes (${classes.length})`}>
            <p className="break-words text-sm">
              {classes.map((s) => `${s.qualified_name} (line ${s.line})`).join(", ") || "None"}
            </p>
          </Section>
          <Section title={`Imports (${analysis.data.imports.length})`}>
            <p className="break-words text-sm">
              {analysis.data.imports.map((i) => `${i.module} (line ${i.line})`).join(", ") || "None"}
            </p>
          </Section>
        </>
      )}
      <Relations title="Depends on (outgoing)" edges={outgoing} end="target" names={names} onNode={onNode} onEdge={onEdge} />
      <Relations title="Used by (incoming)" edges={incoming} end="source" names={names} onNode={onNode} onEdge={onEdge} />
      {text !== undefined && (
        <Section title="Source preview">
          <CodeView text={text} firstLine={first} />
        </Section>
      )}
    </div>
  );
}
