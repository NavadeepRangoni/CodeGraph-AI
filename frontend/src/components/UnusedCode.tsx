import { api } from "../services/projects";
import type { Candidate, UnusedReport } from "../types/api";
import { BUTTON, ErrorText } from "./ui";
import { useReport } from "./useReport";

function Candidates({ items, onNode }: { items: Candidate[]; onNode: (id: string) => void }) {
  return (
    <ul className="space-y-1">
      {items.map((item) => (
        <li key={item.node_id + item.line} className="text-sm">
          <button className="break-all text-sky-300 hover:underline" onClick={() => onNode(item.node_id)}>
            {item.name}
          </button>
          <span className="break-all text-xs text-slate-400">
            {" "}{item.kind} · {item.path}:{item.line} · {item.confidence} confidence
          </span>
          <details className="text-xs text-slate-400">
            <summary>Why</summary>
            <ul className="list-disc pl-4">{item.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
          </details>
        </li>
      ))}
    </ul>
  );
}

export default function UnusedCode({ projectId, onNode }: { projectId: string; onNode: (id: string) => void }) {
  const report = useReport<UnusedReport>();
  const data = report.data;
  const strong = data?.symbols.filter((c) => c.verdict === "no_mention") ?? [];
  const weak = data?.symbols.filter((c) => c.verdict === "mentioned") ?? [];

  return (
    <div className="space-y-2">
      <button className={BUTTON} disabled={report.loading}
        onClick={() => void report.load(() => api.unused(projectId))}>
        Find unused code
      </button>
      {report.loading && <p role="status" className="text-sm text-sky-300">Searching…</p>}
      <ErrorText message={report.error ?? null} />
      {data && (
        <>
          <ul className="list-disc pl-4 text-xs text-amber-300">
            {data.notes.map((note) => <li key={note}>{note}</li>)}
          </ul>
          <h3 className="text-sm font-semibold">Name appears nowhere else ({strong.length})</h3>
          <Candidates items={strong} onNode={onNode} />
          <details>
            <summary className="text-sm font-semibold">Weaker: name appears elsewhere ({weak.length})</summary>
            <Candidates items={weak} onNode={onNode} />
          </details>
          <h3 className="text-sm font-semibold">Files nothing appears to use ({data.files.length})</h3>
          <Candidates items={data.files} onNode={onNode} />
          {data.truncated && <p className="text-xs text-slate-400">The lists were shortened.</p>}
        </>
      )}
    </div>
  );
}
