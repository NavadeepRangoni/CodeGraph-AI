import { useState, type ReactNode } from "react";
import ArchitectureDoc from "./ArchitectureDoc";
import CompareProjects from "./CompareProjects";
import MlPipeline from "./MlPipeline";
import UnusedCode from "./UnusedCode";

const REPORTS = ["Unused code", "ML pipeline", "Architecture", "Compare"] as const;

export default function InsightsPanel({ projectId, onNode }: { projectId: string; onNode: (id: string) => void }) {
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());

  function content(name: (typeof REPORTS)[number]) {
    if (name === "Unused code") return <UnusedCode projectId={projectId} onNode={onNode} />;
    if (name === "ML pipeline") return <MlPipeline projectId={projectId} onNode={onNode} />;
    if (name === "Architecture") return <ArchitectureDoc projectId={projectId} />;
    return <CompareProjects projectId={projectId} />;
  }

  return (
    <div className="space-y-2">
      <p className="text-xs text-slate-400">
        For impact analysis, select something in the graph and choose "Impact of changing this".
      </p>
      {REPORTS.map((name) => (
        <section key={name} className="rounded border border-slate-700">
          <button className="w-full p-2 text-left text-sm font-semibold" aria-expanded={open.has(name)}
            onClick={() => setOpen((current) => {
              const next = new Set(current);
              if (!next.delete(name)) next.add(name);
              return next;
            })}>
            {open.has(name) ? "▾" : "▸"} {name}
          </button>
          {/* Opened once, a report stays loaded while it is folded away. */}
          <Lazy visible={open.has(name)}>{() => content(name)}</Lazy>
        </section>
      ))}
    </div>
  );
}

function Lazy({ visible, children }: { visible: boolean; children: () => ReactNode }) {
  const [seen, setSeen] = useState(false);
  if (visible && !seen) setSeen(true);
  if (!seen) return null;
  return <div className={visible ? "p-2 pt-0" : "hidden"}>{children()}</div>;
}
