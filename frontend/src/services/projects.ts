/** Every request the app makes about projects. */
import axios from "axios";
import type {
  Answer, Comparison, FileAnalysis, FileContent, FlowTrace, Graph, Impact, IndexStatus,
  IndexSummary, LLMStatus, Pipeline, ProjectDetail, ProjectSummary, SystemStatus, TreeNode,
  UnusedReport,
} from "../types/api";

const client = axios.create({ baseURL: "/api", timeout: 60_000 });
// Uploading, analysing, indexing and model answers can take many minutes.
const SLOW = { timeout: 0 };

const base = (id: string) => `/projects/${encodeURIComponent(id)}`;

async function get<T>(url: string, params?: object): Promise<T> {
  return (await client.get<T>(url, { params })).data;
}

async function post<T>(url: string, body?: unknown): Promise<T> {
  return (await client.post<T>(url, body, SLOW)).data;
}

export const api = {
  systemStatus: () => get<SystemStatus>("/system/status"),
  listProjects: () => get<ProjectSummary[]>("/projects"),
  getProject: (id: string) => get<ProjectDetail>(base(id)),
  deleteProject: async (id: string) => {
    await client.delete(base(id), SLOW);
  },
  uploadZip: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return post<ProjectDetail>("/projects/upload", form);
  },
  uploadFolder: (name: string, files: { path: string; file: File }[]) => {
    const form = new FormData();
    form.append("name", name);
    for (const item of files) {
      form.append("files", item.file);
      form.append("paths", item.path);
    }
    return post<ProjectDetail>("/projects/folder", form);
  },
  tree: (id: string) => get<TreeNode>(`${base(id)}/tree`),
  file: (id: string, path: string) => get<FileContent>(`${base(id)}/file`, { path }),
  fileAnalysis: (id: string, path: string) =>
    get<FileAnalysis>(`${base(id)}/analysis/file`, { path }),
  analyze: (id: string) => post<unknown>(`${base(id)}/analyze`),
  buildGraph: (id: string) => post<unknown>(`${base(id)}/graph/build`),
  graph: (id: string, level: "full" | "file") =>
    get<Graph>(`${base(id)}/graph`, { level }),
  flow: (id: string, start: string) =>
    get<FlowTrace>(`${base(id)}/graph/flow`, {
      start, depth: 10, include_unresolved: false,
    }),
  indexStatus: (id: string) => get<IndexStatus>(`${base(id)}/index`),
  buildIndex: (id: string) => post<IndexSummary>(`${base(id)}/index`),
  impact: (id: string, node: string) => get<Impact>(`${base(id)}/impact`, { node }),
  unused: (id: string) => get<UnusedReport>(`${base(id)}/unused`),
  mlPipeline: (id: string) => get<Pipeline>(`${base(id)}/ml-pipeline`),
  architecture: (id: string) => get<string>(`${base(id)}/architecture`),
  compare: (id: string, other: string) =>
    get<Comparison>(`${base(id)}/compare`, { other }),
  llmStatus: () => get<LLMStatus>("/llm/status"),
  ask: (id: string, question: string, preview: boolean) =>
    post<Answer>(`${base(id)}/ask`, { question, preview }),
  explain: (id: string, nodeId: string, preview: boolean) =>
    post<Answer>(`${base(id)}/explain`, { node_id: nodeId, preview }),
  explainConnection: (id: string, source: string, target: string, preview: boolean) =>
    post<Answer>(`${base(id)}/explain/connection`, { source, target, preview }),
};

export function isNotFound(error: unknown): boolean {
  return axios.isAxiosError(error) && error.response?.status === 404;
}

/** The backend's own explanation when it gave one. */
export function errorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    if (!error.response) {
      return "No response from the backend. Check that it is running on port 8000.";
    }
    const detail = (error.response.data as { detail?: unknown } | undefined)?.detail;
    if (typeof detail === "string") return detail;
    return `The request failed with HTTP ${error.response.status}.`;
  }
  return error instanceof Error ? error.message : "Unknown error.";
}
