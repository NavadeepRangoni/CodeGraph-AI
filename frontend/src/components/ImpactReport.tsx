import type { Impact } from "../types/api";
import { ErrorText, QUIET_BUTTON, Section, StatusBadge } from "./ui";

export interface ImpactState {
  loading?: boolean;
  error?: string;
  result?: Impact;
}

interface Props {
  state: ImpactState;
  onNode: (id: string) => void;
  onShow: (impact: Impact) => void;
}

export default function ImpactReport({ state, onNode, onShow }: Props) {
  const { result } = state;
  return (
    <section aria-label="Impact analysis" className="space-y-2 rounded border border-slate-700 p-2">
      {state.loading && <p role="status" className="text-sm text-sky-300">Finding dependents…</p>}
      <ErrorText message={state.error ?? null} />
      {result && (
        <>
          <h2 className="break-all font-semibold">Impact of changing {result.node.label}</h2>
          <p className="text-sm">
            {result.affected.length} part(s) in {result.files.length} other file(s) may be affected,
            including {result.endpoints.length} endpoint(s).
            {result.truncated && " Only the first results are listed."}
          </p>
          <button className={QUIET_BUTTON} onClick={() => onShow(result)}>Show in graph</button>
          <ul className="space-y-1">
            {result.affected.map((item) => (
              <li key={item.node.id} className="flex flex-wrap items-center gap-1 text-sm">
                <button className="break-all text-sky-300 hover:underline" onClick={() => onNode(item.node.id)}>
                  {item.node.label}
                </button>
                <span className="text-xs text-slate-400">
                  {item.depth === 1 ? "direct" : `${item.depth} steps away`} · {item.edge.type}
                </span>
                <StatusBadge status={item.status} />
              </li>
            ))}
          </ul>
          {result.files.length > 0 && (
            <Section title="Files">
              <ul>
                {result.files.map((file) => (
                  <li key={file.path} className="flex flex-wrap items-center gap-1 text-sm">
                    <button className="break-all text-sky-300 hover:underline" onClick={() => onNode(`file:${file.path}`)}>
                      {file.path}
                    </button>
                    <StatusBadge status={file.status} />
                  </li>
                ))}
              </ul>
            </Section>
          )}
          {result.importing_files.length > 0 && (
            <p className="break-all text-xs text-slate-400">
              Files importing the containing file (context only): {result.importing_files.join(", ")}
            </p>
          )}
          <ul className="list-disc pl-4 text-xs text-slate-400">
            {result.notes.map((note) => <li key={note}>{note}</li>)}
          </ul>
        </>
      )}
    </section>
  );
}
