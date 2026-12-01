import BackendStatus from "../components/BackendStatus";
import Dashboard from "../components/Dashboard";
import SystemChecks from "../components/SystemChecks";
import UploadPanel from "../components/UploadPanel";

export default function Home({ onOpen }: { onOpen: (id: string) => void }) {
  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-950 via-slate-900 to-indigo-950 text-slate-100">
      <header className="border-b border-slate-800 px-6 py-4">
        <span className="text-lg font-semibold tracking-tight">
          CodeGraph <span className="text-indigo-400">AI</span>
        </span>
      </header>
      <main className="mx-auto max-w-5xl space-y-6 px-4 py-10">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">
            Understand how your codebase fits together
          </h1>
          <p className="mt-2 text-slate-400">
            Add a project, prepare it, then explore its graph and ask questions.
            Uploaded code is read, never run.
          </p>
        </div>
        <div className="grid gap-6 md:grid-cols-[20rem_1fr]">
          <div className="space-y-6">
            <UploadPanel onUploaded={(project) => onOpen(project.id)} />
            <BackendStatus />
            <SystemChecks />
          </div>
          <Dashboard onOpen={onOpen} />
        </div>
      </main>
    </div>
  );
}
