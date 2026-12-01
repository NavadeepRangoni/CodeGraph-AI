import { useEffect, useState } from "react";
import { api, errorMessage } from "../services/projects";
import type { Changes, Comparison, Dependency, ProjectSummary } from "../types/api";
import { BUTTON, ErrorText, StatusBadge } from "./ui";
import { useReport } from "./useReport";

function Names({ title, items, total }: { title: string; items: string[]; total: number }) {
  return (
    <details>
      <summary className="text-sm">{title} ({total})</summary>
      <ul className="break-all pl-4 text-xs">{items.map((item) => <li key={item}>{item}</li>)}</ul>
      {total > items.length && <p className="text-xs text-slate-400">First {items.length} shown.</p>}
    </details>
  );
}

function Changed({ title, changes }: { title: string; changes: Changes }) {
  return (
    <>
      <Names title={`${title} added`} items={changes.added} total={changes.added_count} />
      <Names title={`${title} removed`} items={changes.removed} total={changes.removed_count} />
    </>
  );
}

function Dependencies({ title, items, total }: { title: string; items: Dependency[]; total: number }) {
  return (
    <details>
      <summary className="text-sm">{title} ({total})</summary>
      <ul className="space-y-1 pl-4 text-xs">
        {items.map((d) => (
          <li key={`${d.source} ${d.type} ${d.target}`} className="break-all">
            {d.source} <b>{d.type}</b> {d.target} <StatusBadge status={d.status} />
          </li>
        ))}
      </ul>
      {total > items.length && <p className="text-xs text-slate-400">First {items.length} shown.</p>}
    </details>
  );
}

export default function CompareProjects({ projectId }: { projectId: string }) {
  const report = useReport<Comparison>();
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [other, setOther] = useState("");
  const [listError, setListError] = useState<string | null>(null);
  const data = report.data;

  function refresh() {
    api.listProjects().then(
      (all) => { setProjects(all.filter((p) => p.id !== projectId)); setListError(null); },
      (failure) => setListError(errorMessage(failure)));
  }

  useEffect(refresh, [projectId]);

  return (
    <div className="space-y-2">
      <p className="text-xs text-slate-400">
        Changes are listed from the chosen (earlier) project to this one. Both need a graph.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <label className="text-sm">
          Compare with{" "}
          <select className="max-w-52 rounded border border-slate-600 bg-slate-900 p-1"
            value={other} onFocus={refresh} onChange={(event) => setOther(event.target.value)}>
            <option value="">Choose a project</option>
            {projects?.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} ({new Date(p.created_at).toLocaleString()})
              </option>
            ))}
          </select>
        </label>
        <button className={BUTTON} disabled={!other || report.loading}
          onClick={() => void report.load(() => api.compare(other, projectId))}>
          Compare
        </button>
      </div>
      {projects?.length === 0 && <p className="text-sm">Upload a second project to compare.</p>}
      {report.loading && <p role="status" className="text-sm text-sky-300">Comparing…</p>}
      <ErrorText message={listError ?? report.error ?? null} />
      {data && (
        <div className="space-y-1">
          <p className="text-sm">
            Compared with {data.base_name}: {data.changed_count} file(s) changed,{" "}
            {data.files.added_count} added, {data.files.removed_count} removed,{" "}
            {data.unchanged_count} unchanged.
          </p>
          <Names title="Files changed" items={data.changed_files} total={data.changed_count} />
          <Changed title="Files" changes={data.files} />
          <Changed title="Functions and classes" changes={data.symbols} />
          <Changed title="Endpoints" changes={data.endpoints} />
          <Dependencies title="Dependencies added" items={data.dependencies_added}
            total={data.dependencies_added_count} />
          <Dependencies title="Dependencies removed" items={data.dependencies_removed}
            total={data.dependencies_removed_count} />
          <Names title="Certainty changed" total={data.status_changes.length}
            items={data.status_changes.map((c) =>
              `${c.source} ${c.type} ${c.target}: ${c.before} → ${c.after}`)} />
          <ul className="list-disc pl-4 text-xs text-slate-400">
            {data.notes.map((note) => <li key={note}>{note}</li>)}
          </ul>
        </div>
      )}
    </div>
  );
}
