import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import ChatPanel, { type Turn } from "../components/ChatPanel";
import EdgeDetails from "../components/EdgeDetails";
import FileDetails from "../components/FileDetails";
import FileExplorer from "../components/FileExplorer";
import GraphCanvas from "../components/GraphCanvas";
import GraphToolbar from "../components/GraphToolbar";
import ImpactReport, { type ImpactState } from "../components/ImpactReport";
import InsightsPanel from "../components/InsightsPanel";
import PipelineBar from "../components/PipelineBar";
import { ErrorText, QUIET_BUTTON } from "../components/ui";
import { api, errorMessage, isNotFound } from "../services/projects";
import type {
  Answer, Graph, GraphEdge, Impact, LLMStatus, ProjectDetail, TreeNode,
} from "../types/api";
import { visibleGraph, type Filters, type Link, type View } from "../utils/graphView";

type Selection =
  | { kind: "node"; id: string }
  | { kind: "edges"; edges: GraphEdge[]; link: string | null }
  | null;

const INITIAL_FILTERS: Filters = {
  hiddenTypes: new Set(),
  statuses: new Set(["VERIFIED", "INFERRED", "UNRESOLVED"]),
  libraries: false,
};

export default function Analysis({ projectId, onBack }: { projectId: string; onBack: () => void }) {
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [tree, setTree] = useState<TreeNode | null>(null);
  const [graphs, setGraphs] = useState<{ full: Graph; files: Graph } | null>(null);
  const [indexed, setIndexed] = useState(false);
  const [model, setModel] = useState<LLMStatus | null>(null);
  const [view, setView] = useState<View>({ kind: "files" });
  const [filters, setFilters] = useState<Filters>(INITIAL_FILTERS);
  const [selection, setSelection] = useState<Selection>(null);
  const [tab, setTab] = useState<"details" | "chat" | "insights">("chat");
  const [impact, setImpact] = useState<ImpactState | null>(null);
  const impactId = useRef(0);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [evidenceOnly, setEvidenceOnly] = useState(false);
  const [connectFrom, setConnectFrom] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const turnId = useRef(0);

  const loadGraph = useCallback(async () => {
    try {
      const [full, files] = await Promise.all([
        api.graph(projectId, "full"), api.graph(projectId, "file"),
      ]);
      setGraphs({ full, files });
      setSelection(null);
      setView({ kind: "files" });
    } catch (failure) {
      if (!isNotFound(failure)) throw failure;
      setGraphs(null); // not built yet
    }
  }, [projectId]);

  const loadIndex = useCallback(async () => {
    setIndexed((await api.indexStatus(projectId)).current);
  }, [projectId]);

  useEffect(() => {
    const report = (failure: unknown) => setError(errorMessage(failure));
    api.getProject(projectId).then(setProject, report);
    api.tree(projectId).then(setTree, report);
    loadGraph().catch(report);
    loadIndex().catch(report);
    api.llmStatus().then(setModel, () => setModel(null));
  }, [projectId, loadGraph, loadIndex]);

  const visible = useMemo(
    () => graphs && visibleGraph(graphs.full, graphs.files, view, filters),
    [graphs, view, filters]);

  const selectNode = useCallback((id: string) => {
    setSelection({ kind: "node", id });
    setTab("details");
  }, []);

  const node = selection?.kind === "node"
    ? graphs?.full.nodes.find((n) => n.id === selection.id) ?? null : null;

  /** Select a node, switching the picture if it is not currently drawn. */
  function reveal(id: string) {
    selectNode(id);
    if (!visible?.nodes.some((n) => n.id === id)) setView({ kind: "focus", nodeId: id });
  }

  function openEdge(edgeId: string) {
    const edge = graphs?.full.edges.find((e) => e.id === edgeId);
    if (!edge) return;
    setSelection({ kind: "edges", edges: [edge], link: null });
    setTab("details");
  }

  function showLink(link: Link) {
    setSelection({ kind: "edges", edges: link.edges, link: link.id });
    setTab("details");
  }

  function showAnswer(answer: Answer) {
    setSelection(null);
    setView({
      kind: "path", title: answer.question,
      nodeIds: answer.highlight.node_ids, edgeIds: answer.highlight.edge_ids,
    });
  }

  async function showFlow(start: string) {
    try {
      const trace = await api.flow(projectId, start);
      const name = graphs?.full.nodes.find((n) => n.id === start)?.label ?? start;
      setError(trace.truncated ? "The flow is long; only its first steps are shown." : null);
      setView({
        kind: "path",
        title: trace.steps.length ? `Possible flow from ${name}` : `Nothing follows from ${name}`,
        nodeIds: [start, ...trace.steps.map((s) => s.to_node), ...trace.steps.map((s) => s.from_node)],
        edgeIds: trace.steps.map((s) => s.edge.id),
      });
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }

  async function showImpact(id: string) {
    const request = ++impactId.current;
    setTab("insights");
    setImpact({ loading: true });
    try {
      const result = await api.impact(projectId, id);
      if (request !== impactId.current) return; // a newer request replaced this one
      setImpact({ result });
      showImpactGraph(result);
    } catch (failure) {
      if (request === impactId.current) setImpact({ error: errorMessage(failure) });
    }
  }

  function showImpactGraph(result: Impact) {
    setSelection(null);
    setView({
      kind: "path",
      title: result.affected.length
        ? `May be affected by changing ${result.node.label}`
        : `No dependent of ${result.node.label} was found`,
      nodeIds: [result.node.id, ...result.members, ...result.affected.map((a) => a.node.id)],
      edgeIds: result.affected.map((a) => a.edge.id),
    });
  }

  async function answer(label: string, request: () => Promise<Answer>) {
    const id = ++turnId.current;
    setTab("chat");
    setBusy(true);
    setTurns((all) => [...all, { id, label }]);
    const finish = (result: Partial<Turn>) =>
      setTurns((all) => all.map((turn) => (turn.id === id ? { ...turn, ...result } : turn)));
    try {
      const result = await request();
      finish({ answer: result, label: result.question });
      if (result.flow.length) showAnswer(result);
    } catch (failure) {
      finish({ error: errorMessage(failure) });
    } finally {
      setBusy(false);
    }
  }

  function needsIndex(): boolean {
    if (indexed) return false;
    setError('Explanations need the search index. Use "Prepare project".');
    return true;
  }

  const nodeById = (id: string | null) => graphs?.full.nodes.find((n) => n.id === id) ?? null;

  return (
    <main className="flex h-screen flex-col bg-slate-950 text-slate-100">
      <header className="flex flex-wrap items-center gap-3 border-b border-slate-800 px-3 py-2">
        <button className={QUIET_BUTTON} onClick={onBack}>← Projects</button>
        <h1 className="font-semibold">{project?.name ?? "Loading…"}</h1>
        <span className="text-xs text-slate-400">
          {project?.frameworks.map((f) => f.name).join(", ")}
          {project && project.skipped.total > 0 && ` · ${project.skipped.total} files skipped`}
        </span>
        <div className="ml-auto">
          <PipelineBar
            projectId={projectId} hasGraph={graphs !== null} indexed={indexed}
            onGraph={async () => {
              // Earlier answers point at the graph that is being replaced.
              setTurns([]);
              impactId.current += 1;
              setImpact(null);
              setConnectFrom(null);
              setIndexed(false);
              await loadGraph();
            }}
            onIndexed={() => setIndexed(true)}
          />
        </div>
      </header>
      <ErrorText message={error} />
      <div className="grid min-h-0 flex-1 grid-cols-1 overflow-auto lg:grid-cols-[16rem_1fr_26rem] lg:overflow-hidden">
        <nav aria-label="Files" className="max-h-64 overflow-auto border-r border-slate-800 p-2 lg:max-h-none">
          {tree && (
            <FileExplorer
              node={tree}
              selected={node?.path ?? null}
              onSelect={(path) => {
                if (graphs) reveal(`file:${path}`);
                else setError('Use "Prepare project" to inspect files.');
              }}
            />
          )}
        </nav>
        <div className="flex min-h-[28rem] min-w-0 flex-col">
          {graphs && visible ? (
            <>
              <GraphToolbar
                graph={graphs.full} view={view} visible={visible} filters={filters}
                onView={(next) => { setSelection(null); setView(next); }}
                onFilters={setFilters}
                onFound={(id) => { selectNode(id); setView({ kind: "focus", nodeId: id }); }}
              />
              <div className="min-h-0 flex-1">
                <GraphCanvas
                  visible={visible}
                  selectedNode={selection?.kind === "node" ? selection.id : null}
                  selectedLink={selection?.kind === "edges" ? selection.link : null}
                  onNode={selectNode} onLink={showLink} onClear={() => setSelection(null)}
                />
              </div>
            </>
          ) : (
            <p className="m-auto max-w-sm text-center text-slate-400">
              No graph yet. Use "Prepare project" to analyse the code and build it.
            </p>
          )}
        </div>
        <aside className="flex min-h-[28rem] min-w-0 flex-col border-l border-slate-800">
          <div role="tablist" className="flex border-b border-slate-800">
            {(["chat", "details", "insights"] as const).map((name) => (
              <button key={name} role="tab" aria-selected={tab === name}
                className={`flex-1 py-2 text-sm capitalize ${tab === name ? "border-b-2 border-sky-500 font-semibold" : "text-slate-400"}`}
                onClick={() => setTab(name)}>
                {name}
              </button>
            ))}
          </div>
          {/* Kept mounted, so reports survive a look at another tab. */}
          <div className={tab === "insights" ? "min-h-0 flex-1 space-y-4 overflow-auto p-3" : "hidden"}>
            {graphs ? (
              <>
                {impact && <ImpactReport state={impact} onNode={reveal} onShow={showImpactGraph} />}
                <InsightsPanel
                  // A rebuilt graph makes earlier reports out of date.
                  key={graphs.full.built_at ?? "graph"}
                  projectId={projectId} onNode={reveal}
                />
              </>
            ) : (
              <p className="text-sm text-slate-400">Use "Prepare project" to see reports.</p>
            )}
          </div>
          <div className={tab === "insights" ? "hidden" : "min-h-0 flex-1 overflow-auto p-3"}>
            {tab === "chat" ? (
              <ChatPanel
                turns={turns} busy={busy} ready={indexed} model={model}
                evidenceOnly={evidenceOnly} onEvidenceOnly={setEvidenceOnly}
                onAsk={(question) => void answer(question, () => api.ask(projectId, question, evidenceOnly))}
                onShow={showAnswer} onOpenEdge={openEdge}
                onOpenSource={(source) => reveal(`file:${source.path}`)}
              />
            ) : graphs && node ? (
              <FileDetails
                key={node.id} projectId={projectId} graph={graphs.full} node={node}
                onNode={reveal}
                onEdge={(edge) => openEdge(edge.id)}
                onFocus={(id) => setView({ kind: "focus", nodeId: id })}
                onFlow={(id) => void showFlow(id)}
                onImpact={(id) => void showImpact(id)}
                onExplain={(id) => {
                  if (!needsIndex() && !busy) {
                    void answer(`Explain ${node.label}`, () => api.explain(projectId, id, evidenceOnly));
                  }
                }}
                connectFrom={nodeById(connectFrom)}
                onConnectFrom={(from) => setConnectFrom(from.id)}
                onConnectTo={(id) => {
                  if (!needsIndex() && !busy && connectFrom) {
                    void answer("Explain connection",
                      () => api.explainConnection(projectId, connectFrom, id, evidenceOnly));
                  }
                }}
              />
            ) : graphs && selection?.kind === "edges" ? (
              <EdgeDetails projectId={projectId} graph={graphs.full} edges={selection.edges} onNode={reveal} />
            ) : (
              <p className="text-sm text-slate-400">Select a file, a node or a line to see its details.</p>
            )}
          </div>
        </aside>
      </div>
    </main>
  );
}
