import { lazy, Suspense, useEffect, useState } from "react";
import Home from "./pages/Home";

// The graph libraries are only downloaded when a project is opened.
const Analysis = lazy(() => import("./pages/Analysis"));

/** The open project lives in the address (#/project/<id>), so reload keeps it. */
function projectFromAddress(): string | null {
  return /^#\/project\/([0-9a-f]{32})$/.exec(window.location.hash)?.[1] ?? null;
}

export default function App() {
  const [projectId, setProjectId] = useState(projectFromAddress);

  useEffect(() => {
    const update = () => setProjectId(projectFromAddress());
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);

  function open(id: string | null) {
    window.location.hash = id ? `/project/${id}` : "";
    setProjectId(id);
  }

  if (!projectId) return <Home onOpen={open} />;
  return (
    <Suspense fallback={<p className="p-6 text-slate-300">Loading…</p>}>
      <Analysis key={projectId} projectId={projectId} onBack={() => open(null)} />
    </Suspense>
  );
}
