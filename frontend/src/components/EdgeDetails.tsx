import type { Graph, GraphEdge } from "../types/api";
import { useFile } from "./FileDetails";
import { CodeView, ErrorText, Section, StatusBadge } from "./ui";

interface Props {
  projectId: string;
  graph: Graph;
  edges: GraphEdge[];
  onNode: (id: string) => void;
}

function Evidence({ projectId, graph, edge, onNode }: Omit<Props, "edges"> & { edge: GraphEdge }) {
  const { file, error } = useFile(projectId, edge.source_file);
  const name = (id: string) => graph.nodes.find((n) => n.id === id)?.label ?? id;
  const line = edge.line;
  const first = line ? Math.max(1, line - 3) : 1;
  const snippet = line ? file?.content.split("\n").slice(first - 1, line + 3).join("\n") : undefined;
  return (
    <article className="space-y-2 rounded border border-slate-700 p-2">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-semibold">{edge.type}</h3>
        <StatusBadge status={edge.status} />
        <span className="text-xs text-slate-400">confidence {edge.confidence}</span>
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 text-sm">
        <dt className="text-slate-400">From</dt>
        <dd><button className="break-all text-sky-300 hover:underline" onClick={() => onNode(edge.source)}>{name(edge.source)}</button></dd>
        <dt className="text-slate-400">To</dt>
        <dd><button className="break-all text-sky-300 hover:underline" onClick={() => onNode(edge.target)}>{name(edge.target)}</button></dd>
        <dt className="text-slate-400">File</dt>
        <dd className="break-all">{edge.source_file ?? "none"}</dd>
        <dt className="text-slate-400">Line</dt>
        <dd>{line ?? "none"}{edge.occurrences > 1 ? ` (${edge.occurrences} places: ${[line, ...edge.lines].join(", ")})` : ""}</dd>
      </dl>
      <Section title="Why this is recorded">
        <p className="text-sm">{edge.evidence}</p>
      </Section>
      <ErrorText message={error ?? null} />
      {snippet !== undefined && (
        <Section title="Source">
          <CodeView text={snippet} firstLine={first} highlight={new Set([line!])} />
        </Section>
      )}
    </article>
  );
}

export default function EdgeDetails({ edges, ...rest }: Props) {
  return (
    <div className="space-y-3">
      {edges.length > 1 && <p className="text-sm text-slate-300">{edges.length} relationships on this line.</p>}
      {edges.slice(0, 10).map((edge) => <Evidence key={edge.id} edge={edge} {...rest} />)}
    </div>
  );
}
