import { useCallback, useEffect, useState } from "react";
import { api, errorMessage } from "../services/projects";
import type { ProjectSummary } from "../types/api";
import { BUTTON, ErrorText, QUIET_BUTTON } from "./ui";

export default function Dashboard({ onOpen }: { onOpen: (id: string) => void }) {
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setProjects(await api.listProjects());
      setError(null);
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function remove(project: ProjectSummary) {
    if (!window.confirm(`Delete "${project.name}" and its stored data?`)) return;
    try {
      await api.deleteProject(project.id);
      await load();
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }

  return (
    <section className="space-y-3 rounded-lg border border-slate-700 bg-slate-900 p-4">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">Projects</h2>
        <button className={QUIET_BUTTON} onClick={() => void load()}>Refresh</button>
      </div>
      <ErrorText message={error} />
      {projects?.length === 0 && <p className="text-sm text-slate-400">No projects yet.</p>}
      <ul className="divide-y divide-slate-800">
        {projects?.map((project) => (
          <li key={project.id} className="flex flex-wrap items-center gap-3 py-2">
            <div className="min-w-0 flex-1">
              <p className="truncate font-medium">{project.name}</p>
              <p className="text-xs text-slate-400">
                {project.file_count} files ·{" "}
                {Object.entries(project.languages).map(([name, n]) => `${name} ${n}`).join(", ") || "no code"} ·{" "}
                {new Date(project.created_at).toLocaleString()}
              </p>
            </div>
            <button className={BUTTON} onClick={() => onOpen(project.id)}>Open</button>
            <button className={QUIET_BUTTON} aria-label={`Delete ${project.name}`} onClick={() => void remove(project)}>
              Delete
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
