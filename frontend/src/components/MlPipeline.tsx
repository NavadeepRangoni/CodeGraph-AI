import { api } from "../services/projects";
import type { Pipeline } from "../types/api";
import { BUTTON, ErrorText, StatusBadge } from "./ui";
import { useReport } from "./useReport";

export default function MlPipeline({ projectId, onNode }: { projectId: string; onNode: (id: string) => void }) {
  const report = useReport<Pipeline>();
  const data = report.data;
  const stages = data?.stages.filter((stage) => stage.steps.length > 0) ?? [];

  return (
    <div className="space-y-2">
      <button className={BUTTON} disabled={report.loading}
        onClick={() => void report.load(() => api.mlPipeline(projectId))}>
        Show ML pipeline
      </button>
      {report.loading && <p role="status" className="text-sm text-sky-300">Searching…</p>}
      <ErrorText message={report.error ?? null} />
      {data && (
        <>
          {data.libraries.length > 0 && (
            <p className="text-xs text-slate-400">Libraries: {data.libraries.join(", ")}</p>
          )}
          <ol aria-label="Pipeline stages">
            {stages.map((stage, index) => (
              <li key={stage.key}>
                {index > 0 && <div aria-hidden="true" className="text-center text-slate-500">↓</div>}
                <div className="rounded border border-slate-600 p-2">
                  <h3 className="text-sm font-semibold">{stage.title}</h3>
                  <ul className="space-y-1">
                    {stage.steps.map((step) => (
                      <li key={step.id} className="flex flex-wrap items-center gap-1 text-sm" title={step.basis}>
                        <button className="break-all text-sky-300 hover:underline" onClick={() => onNode(step.node_id)}>
                          {step.call}
                        </button>
                        <span className="break-all text-xs text-slate-400">{step.path}:{step.line}</span>
                        <StatusBadge status={step.status} />
                      </li>
                    ))}
                  </ul>
                </div>
              </li>
            ))}
          </ol>
          <ul className="list-disc pl-4 text-xs text-slate-400">
            {data.notes.map((note) => <li key={note}>{note}</li>)}
          </ul>
        </>
      )}
    </div>
  );
}
