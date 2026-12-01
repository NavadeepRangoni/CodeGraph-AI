import { useEffect, useState } from "react";
import { describeError, fetchHealth } from "../services/api";
import type { HealthResponse } from "../types/health";

type State =
  | { kind: "loading" }
  | { kind: "online"; health: HealthResponse }
  | { kind: "offline"; message: string };

export default function BackendStatus() {
  const [state, setState] = useState<State>({ kind: "loading" });
  // Changing this number re-runs the effect, which repeats the check.
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setState({ kind: "loading" });

    fetchHealth(controller.signal)
      .then((health) => {
        if (!controller.signal.aborted) setState({ kind: "online", health });
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setState({ kind: "offline", message: describeError(error) });
        }
      });

    // Cancel the request if the component unmounts or a new check starts.
    return () => controller.abort();
  }, [attempt]);

  return (
    <section
      aria-label="Backend status"
      className="rounded-xl border border-slate-800 bg-slate-900/70 p-6"
    >
      <div role="status">
        {state.kind === "loading" && (
          <p className="text-slate-300">Checking backend…</p>
        )}

        {state.kind === "online" && (
          <>
            <p className="font-semibold text-emerald-400">● Backend connected</p>
            <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
              <dt className="text-slate-400">Application</dt>
              <dd>{state.health.app_name}</dd>
              <dt className="text-slate-400">Version</dt>
              <dd>{state.health.version}</dd>
              <dt className="text-slate-400">Python</dt>
              <dd>{state.health.python_version}</dd>
              <dt className="text-slate-400">Server time</dt>
              <dd>{new Date(state.health.timestamp).toLocaleString()}</dd>
            </dl>
          </>
        )}

        {state.kind === "offline" && (
          <>
            <p className="font-semibold text-rose-400">● Backend unreachable</p>
            <p className="mt-2 text-sm text-slate-300">{state.message}</p>
          </>
        )}
      </div>

      <button
        type="button"
        onClick={() => setAttempt((value) => value + 1)}
        disabled={state.kind === "loading"}
        className="mt-5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
      >
        Check again
      </button>
    </section>
  );
}
