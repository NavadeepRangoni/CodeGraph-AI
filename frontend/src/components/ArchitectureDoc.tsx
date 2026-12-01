import { api } from "../services/projects";
import { BUTTON, ErrorText, QUIET_BUTTON } from "./ui";
import { useReport } from "./useReport";

function download(text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "ARCHITECTURE.md";
  link.click();
  URL.revokeObjectURL(url);
}

export default function ArchitectureDoc({ projectId }: { projectId: string }) {
  const report = useReport<string>();
  const text = report.data;

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <button className={BUTTON} disabled={report.loading}
          onClick={() => void report.load(() => api.architecture(projectId))}>
          Write architecture document
        </button>
        {text !== undefined && (
          <button className={QUIET_BUTTON} onClick={() => download(text)}>Download .md</button>
        )}
      </div>
      {report.loading && <p role="status" className="text-sm text-sky-300">Writing…</p>}
      <ErrorText message={report.error ?? null} />
      {text !== undefined && (
        // Shown as plain text: names come from uploaded code.
        <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded border border-slate-700 p-2 text-xs">
          {text}
        </pre>
      )}
    </div>
  );
}
