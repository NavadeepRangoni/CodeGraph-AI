import { useState, type FormEvent } from "react";
import type { Answer, LLMStatus, Source } from "../types/api";
import { BUTTON, CodeView, ErrorText, QUIET_BUTTON, Section, StatusBadge } from "./ui";

export interface Turn {
  id: number;
  label: string;
  answer?: Answer;
  error?: string;
}

const GROUNDING: Record<Answer["grounding"], string> = {
  cited: "Cites existing evidence (not proof it is correct)",
  uncited: "Cites no evidence: treat as unsupported",
  invalid_citations: "Cites evidence that does not exist",
  not_generated: "No model answer",
};

interface Props {
  turns: Turn[];
  busy: boolean;
  ready: boolean; // the search index exists
  model: LLMStatus | null;
  evidenceOnly: boolean;
  onEvidenceOnly: (value: boolean) => void;
  onAsk: (question: string) => void;
  onShow: (answer: Answer) => void;
  onOpenSource: (source: Source) => void;
  onOpenEdge: (edgeId: string) => void;
}

function AnswerView({ answer, onShow, onOpenSource, onOpenEdge }:
  Pick<Props, "onShow" | "onOpenSource" | "onOpenEdge"> & { answer: Answer }) {
  return (
    <div className="space-y-2">
      {answer.answer !== null && (
        <>
          <p className="whitespace-pre-wrap text-sm">{answer.answer}</p>
          <p className={`text-xs ${answer.grounding === "cited" ? "text-slate-400" : "text-rose-300"}`}>
            {GROUNDING[answer.grounding]} · {answer.model}
          </p>
        </>
      )}
      {answer.warnings.length > 0 && (
        <ul className="list-disc space-y-0.5 pl-5 text-xs text-amber-300">
          {answer.warnings.map((warning) => <li key={warning}>{warning}</li>)}
        </ul>
      )}
      {answer.flow.length > 0 && (
        <Section title="Flow from static analysis">
          <button className={QUIET_BUTTON} onClick={() => onShow(answer)}>Show in graph</button>
          <ol className="space-y-1">
            {answer.flow.map((step) => (
              <li key={step.id}>
                <button className="w-full rounded p-1 text-left text-xs hover:bg-slate-800" onClick={() => onOpenEdge(step.edge_id)}>
                  <b>[{step.id}]</b> {step.from_label}{" "}
                  <span className="text-slate-400">{step.type === "EXPOSES_API" ? "HANDLED BY" : step.type}</span>{" "}
                  {step.to_label} <StatusBadge status={step.status} />
                </button>
              </li>
            ))}
          </ol>
        </Section>
      )}
      {answer.sources.length > 0 && (
        <Section title="Sources">
          {answer.sources.map((source) => (
            <details key={source.id} className="text-xs">
              <summary className="cursor-pointer break-all">
                <b>[{source.id}]</b> {source.path}:{source.start_line}-{source.end_line} {source.symbol}
              </summary>
              <CodeView text={source.text} firstLine={source.start_line} />
              <button className={QUIET_BUTTON} onClick={() => onOpenSource(source)}>Open in details</button>
            </details>
          ))}
        </Section>
      )}
    </div>
  );
}

export default function ChatPanel(props: Props) {
  const [question, setQuestion] = useState("");
  const { turns, busy, ready, model } = props;

  function submit(event: FormEvent) {
    event.preventDefault();
    const text = question.trim();
    if (!text || busy || !ready) return;
    setQuestion("");
    props.onAsk(text);
  }

  return (
    <div className="flex h-full flex-col gap-3">
      {model && !model.installed && (
        <p className="text-sm text-amber-300">
          {model.message} You can still tick "Evidence only".
        </p>
      )}
      {!ready && (
        <p className="text-sm text-amber-300">
          Questions need the search index. Use "Prepare project" at the top.
        </p>
      )}
      <div className="min-h-0 flex-1 space-y-4 overflow-auto" aria-live="polite">
        {turns.length === 0 && (
          <p className="text-sm text-slate-400">
            Try: "Explain what happens when I click the Login button". Each question is answered on its own.
          </p>
        )}
        {turns.map((turn) => (
          <article key={turn.id} className="space-y-2 border-b border-slate-800 pb-3">
            <h3 className="text-sm font-semibold text-sky-300">{turn.label}</h3>
            {turn.answer && <AnswerView answer={turn.answer} {...props} />}
            <ErrorText message={turn.error ?? null} />
            {!turn.answer && !turn.error && (
              <p role="status" className="text-sm text-slate-400">Working… a local model can take minutes.</p>
            )}
          </article>
        ))}
      </div>
      <form onSubmit={submit} className="space-y-2">
        <textarea
          aria-label="Question" rows={3} maxLength={1000} value={question}
          className="w-full rounded border border-slate-600 bg-slate-950 p-2 text-sm"
          placeholder="Ask about this project"
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) submit(event);
          }}
        />
        <div className="flex items-center justify-between gap-2">
          <label className="flex items-center gap-1 text-sm">
            <input type="checkbox" checked={props.evidenceOnly} onChange={(e) => props.onEvidenceOnly(e.target.checked)} />
            Evidence only (no model)
          </label>
          <button className={BUTTON} disabled={busy || !ready || !question.trim()}>Ask</button>
        </div>
      </form>
    </div>
  );
}
