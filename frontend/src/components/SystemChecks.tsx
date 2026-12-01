import { useCallback, useEffect, useState } from "react";
import { api, errorMessage } from "../services/projects";
import type { SystemStatus } from "../types/api";
import { ErrorText, QUIET_BUTTON } from "./ui";

/** What is installed, and what to do about anything missing. */
export default function SystemChecks() {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    setStatus(null);
    try {
      setStatus(await api.systemStatus());
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <section aria-label="System checks" className="space-y-2 rounded-lg border border-slate-700 bg-slate-900 p-4">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">System checks</h2>
        <button className={QUIET_BUTTON} onClick={() => void load()}>Check</button>
      </div>
      {!status && !error && <p role="status" className="text-sm text-slate-400">Checking…</p>}
      <ErrorText message={error} />
      <ul className="space-y-2">
        {status?.checks.map((check) => (
          <li key={check.name} className="text-sm">
            <span className={check.ready ? "text-emerald-300" : "text-amber-300"}>
              {check.ready ? "✓" : "!"} {check.name}
            </span>
            <p className="break-words text-xs text-slate-400">{check.detail}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}
