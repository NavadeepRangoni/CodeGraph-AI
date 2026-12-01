/** Mirrors the backend's response shapes. */
export interface ProjectSummary {
  id: string;
  name: string;
  source: "zip" | "folder";
  created_at: string;
  file_count: number;
  total_bytes: number;
  languages: Record<string, number>;
}

export interface ProjectDetail extends ProjectSummary {
  frameworks: { name: string; evidence_file: string }[];
  warnings: string[];
  skipped: { total: number; by_reason: Record<string, number> };
}

export interface TreeNode {
  name: string;
  path: string;
  type: "folder" | "file";
  language: string | null;
  children: TreeNode[];
}

export type Status = "VERIFIED" | "INFERRED" | "UNRESOLVED";

export interface GraphNode {
  id: string;
  type: string;
  label: string;
  path: string | null;
  line: number | null;
  end_line: number | null;
  language: string | null;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  type: string;
  source_file: string | null;
  line: number | null;
  confidence: string;
  status: Status;
  evidence: string;
  occurrences: number;
  lines: number[];
}

export interface Graph {
  built_at?: string;
  nodes: GraphNode[];
  edges: GraphEdge[];
  warnings: string[];
}

export interface FlowTrace {
  steps: { depth: number; from_node: string; to_node: string; edge: GraphEdge }[];
  truncated: boolean;
}

export interface FileContent {
  path: string;
  language: string | null;
  content: string;
}

export interface FileAnalysis {
  status: "ok" | "partial" | "failed";
  errors: string[];
  imports: { module: string; line: number; names: { name: string }[] }[];
  symbols: { kind: string; qualified_name: string; line: number }[];
}

export interface IndexStatus {
  indexed: boolean;
  current: boolean;
}

export interface LLMStatus {
  reachable: boolean;
  installed: boolean;
  model: string;
  message: string;
}

export interface Source {
  id: string;
  path: string;
  start_line: number;
  end_line: number;
  symbol: string | null;
  text: string;
}

export interface FlowStep {
  id: string;
  from_label: string;
  to_label: string;
  type: string;
  status: Status;
  source_file: string | null;
  line: number | null;
  edge_id: string;
}

export interface Answer {
  question: string;
  answer: string | null;
  model: string | null;
  grounding: "cited" | "uncited" | "invalid_citations" | "not_generated";
  sources: Source[];
  flow: FlowStep[];
  highlight: { node_ids: string[]; edge_ids: string[] };
  warnings: string[];
}

export interface SystemStatus {
  version: string;
  ready: boolean;
  checks: { name: string; ready: boolean; detail: string }[];
}

export interface IndexSummary {
  chunk_count: number;
  reused_chunks: number;
  embedded_chunks: number;
}

export interface Impact {
  node: GraphNode;
  members: string[];
  affected: {
    node: GraphNode; depth: number; status: Status; depends_on: string; edge: GraphEdge;
  }[];
  files: { path: string; status: Status; count: number }[];
  endpoints: string[];
  importing_files: string[];
  truncated: boolean;
  notes: string[];
}

export interface Candidate {
  node_id: string;
  kind: string;
  name: string;
  path: string;
  line: number;
  verdict: "no_mention" | "mentioned";
  confidence: "medium" | "low";
  reasons: string[];
}

export interface UnusedReport {
  symbols: Candidate[];
  files: Candidate[];
  truncated: boolean;
  notes: string[];
}

export interface PipelineStep {
  id: string;
  call: string;
  path: string;
  line: number;
  caller: string | null;
  node_id: string;
  status: Status;
  basis: string;
}

export interface Pipeline {
  stages: { key: string; title: string; steps: PipelineStep[] }[];
  links: { source: string; target: string; status: Status }[];
  libraries: string[];
  truncated: boolean;
  notes: string[];
}

export interface Changes {
  added: string[];
  removed: string[];
  added_count: number;
  removed_count: number;
}

export interface Dependency {
  source: string;
  type: string;
  target: string;
  status: Status;
}

export interface Comparison {
  base_name: string;
  files: Changes;
  changed_files: string[];
  changed_count: number;
  unchanged_count: number;
  symbols: Changes;
  endpoints: Changes;
  dependencies_added: Dependency[];
  dependencies_removed: Dependency[];
  dependencies_added_count: number;
  dependencies_removed_count: number;
  status_changes: (Omit<Dependency, "status"> & { before: Status; after: Status })[];
  notes: string[];
}
