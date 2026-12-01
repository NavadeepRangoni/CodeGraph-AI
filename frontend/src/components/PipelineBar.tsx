import { useState } from "react";
import { api, errorMessage } from "../services/projects";
import { BUTTON, ErrorText } from "./ui";

interface Props {
  projectId: string;
  hasGraph: boolean;
  indexed: boolean;
  onGraph: () => Promise<void>;
  onIndexed: () => void;
}

export default function PipelineBar({ projectId, hasGraph, indexed, onGraph, onIndexed }: Props) {
  const [step, setStep] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [summary, setSummary] = useState<string | null>(null);

  async function prepare(everything: boolean) {
    setError(null);
    setSummary(null);
    let current = "";
    try {
      if (everything || !hasGraph) {
        current = "Analysing code";
        setStep(current);
        await api.analyze(projectId);
        current = "Building the graph";
        setStep(current);
        await api.buildGraph(projectId);
        await onGraph();
      }
      current = "Creating the search index";
      setStep(current);
      const built = await api.buildIndex(projectId);
      onIndexed();
      setSummary(`Indexed ${built.chunk_count} chunks: ${built.embedded_chunks} embedded, `
        + `${built.reused_chunks} reused from the cache.`);
    } catch (failure) {
      setError(`${current} failed. ${errorMessage(failure)}`);
    } finally {
      setStep(null);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-3">
      <span className="text-xs text-slate-400">
        Graph: {hasGraph ? "ready" : "not built"} · Search index: {indexed ? "ready" : "not ready"}
      </span>
      <button className={BUTTON} disabled={step !== null} onClick={() => void prepare(hasGraph && indexed)}>
        {hasGraph && indexed ? "Rebuild" : "Prepare project"}
      </button>
      {step && <span role="status" className="text-sm text-sky-300">{step}…</span>}
      {summary && !step && <span role="status" className="text-xs text-slate-400">{summary}</span>}
      <ErrorText message={error} />
    </div>
  );
}
