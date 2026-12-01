import { useEffect, useRef, useState } from "react";
import { api, errorMessage } from "../services/projects";
import type { ProjectDetail } from "../types/api";
import { BUTTON, ErrorText } from "./ui";

// The backend applies the full rules. Skipping these here avoids sending them.
const IGNORED = new Set([
  "node_modules", ".git", ".venv", "venv", "__pycache__", "dist", "build",
  ".next", "target",
]);
const MAX_FILE_BYTES = 1024 * 1024;
const SECRET = /^(\.env(\..*)?|.*\.(pem|key|p12|pfx)|id_rsa.*)$/i;

export function selectFolderFiles(files: File[]) {
  const wanted = files
    .map((file) => ({ file, path: file.webkitRelativePath || file.name }))
    .filter(({ file, path }) =>
      file.size <= MAX_FILE_BYTES && !SECRET.test(file.name)
      && !path.split("/").slice(0, -1).some((part) => IGNORED.has(part.toLowerCase())));
  return {
    name: wanted[0]?.path.split("/")[0] || "Local folder",
    wanted,
    leftOut: files.length - wanted.length,
  };
}

export default function UploadPanel({ onUploaded }: { onUploaded: (p: ProjectDetail) => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const folderInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    // Not part of React's typed attributes.
    folderInput.current?.setAttribute("webkitdirectory", "");
  }, []);

  async function run(label: string, upload: () => Promise<ProjectDetail>) {
    setBusy(label);
    setError(null);
    try {
      onUploaded(await upload());
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(null);
    }
  }

  function chooseFolder(files: File[]) {
    if (files.length === 0) return;
    const { name, wanted, leftOut } = selectFolderFiles(files);
    if (wanted.length === 0) {
      setError("That folder has no files that can be indexed.");
      return;
    }
    void run(`Uploading ${wanted.length} files (${leftOut} left out)…`,
      () => api.uploadFolder(name, wanted));
  }

  return (
    <section className="space-y-3 rounded-lg border border-slate-700 bg-slate-900 p-4">
      <h2 className="font-semibold">Add a project</h2>
      <label className="block text-sm">
        <span className="mb-1 block text-slate-300">ZIP archive</span>
        <input
          type="file" accept=".zip" disabled={busy !== null}
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) void run(`Uploading ${file.name}…`, () => api.uploadZip(file));
          }}
        />
      </label>
      <div>
        <button className={BUTTON} disabled={busy !== null} onClick={() => folderInput.current?.click()}>
          Choose a local folder
        </button>
        <input
          ref={folderInput} type="file" multiple hidden aria-label="Local folder"
          onChange={(event) => {
            const files = Array.from(event.target.files ?? []);
            event.target.value = "";
            chooseFolder(files);
          }}
        />
        <p className="mt-1 text-xs text-slate-400">
          Your browser asks for permission. Files are copied to the backend on this computer.
        </p>
      </div>
      {busy && <p role="status" className="text-sm text-sky-300">{busy}</p>}
      <ErrorText message={error} />
    </section>
  );
}
