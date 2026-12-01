/** Small pieces shared by several components. */
import type { ReactNode } from "react";
import type { Status } from "../types/api";

export const BUTTON =
  "rounded-md bg-sky-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-sky-500 disabled:cursor-not-allowed disabled:opacity-50";
export const QUIET_BUTTON =
  "rounded-md border border-slate-600 px-2.5 py-1 text-sm hover:bg-slate-800 disabled:opacity-50";

const STATUS_STYLE: Record<Status, string> = {
  VERIFIED: "border-emerald-600 text-emerald-300",
  INFERRED: "border-amber-500 border-dashed text-amber-300",
  UNRESOLVED: "border-rose-500 border-dotted text-rose-300",
};

export function StatusBadge({ status }: { status: Status }) {
  return (
    <span className={`rounded border px-1.5 text-xs font-semibold ${STATUS_STYLE[status]}`}>
      {status}
    </span>
  );
}

export function ErrorText({ message }: { message: string | null }) {
  if (!message) return null;
  return <p role="alert" className="text-sm text-rose-300">{message}</p>;
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-1">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">{title}</h3>
      {children}
    </section>
  );
}

/** Source lines with numbers. Text is rendered as text, never as HTML. */
export function CodeView(
  { text, firstLine = 1, highlight }:
  { text: string; firstLine?: number; highlight?: ReadonlySet<number> },
) {
  const lines = text.split("\n").slice(0, 2000);
  return (
    <pre className="max-h-80 overflow-auto rounded border border-slate-700 bg-slate-950 p-2 text-xs leading-5">
      {lines.map((line, index) => {
        const number = firstLine + index;
        return (
          <div key={number} className={highlight?.has(number) ? "bg-sky-900/60" : undefined}>
            <span className="mr-3 inline-block w-8 select-none text-right text-slate-500">{number}</span>
            {line}
          </div>
        );
      })}
    </pre>
  );
}
