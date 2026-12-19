export type Mapping = Record<"case_id" | "sessions" | "query" | "ground_truth" | "category", string>;
export interface Sample {
  case_id: string;
  category: string;
  query: string;
  ground_truth: unknown;
  sessions: unknown[];
}
export interface Split {
  name: string;
  count: number;
  seed: number | null;
}
export interface DatasetInput {
  name: string;
  source_path: string;
  field_mapping: Mapping;
}
export interface Dataset extends DatasetInput {
  storage?: "import" | "reference";
  total_cases?: number;
  format?: "mapped" | "fh";
  keyword_cases?: number;
  part?: string;
  id: string;
  splits: Split[];
}
export type Params = {
  top_k?: number;
  concurrency?: number;
  ingest_wait_ms?: number;
  timeout_sec?: number;
};
export type Endpoint = { path: string; method: string };
export interface RetrievalProfile {
  semantic_conditions?: "off" | "scan";
  adaptive_schema?: "off" | "shadow" | "rank" | "aware" | "recall" | "revision" | "semantic" | "compiled" | "verified" | "domain" | "layers";
  domain_revision?: "off" | "proposal";
  version: 2;
  features: Record<"scope_revision" | "support_state" | "recheck" | "evidence_sets" | "source_span", 0 | 1 | 2>;
  lexical: "legacy" | "cjk23" | "cjk23-protect" | "cjk23-joint";
  embedding: "off" | "nomic" | "nomic-prefix" | "qwen3-06b" | "qwen3-onnx";
  fusion: "off" | "weighted_rrf";
  extraction: "raw" | "rules" | "llm" | "cascade" | "none" | "oracle";
  reranker: "off" | "qwen3-8b" | "qwen3-8b-pre" | "qwen3-8b-check" | "qwen3-8b-direct";
  rsi: "off" | "shadow";
}
export interface SystemConfig {
  name: string;
  version: string;
  default_params: Params;
  payload_mapping: Record<string, unknown>;
}
export type SystemInput = SystemConfig &
  (
    | {
        adapter_type: "local_python";
        connection: { arm: "dmsa"; retrieval?: RetrievalProfile } | { arm: "sparse" | "no_memory" | "mem0" | "memobase" };
      }
    | {
        adapter_type: "http_custom";
        connection: {
          base_url: string;
          headers: Record<string, string>;
          endpoints: Record<string, Endpoint>;
        };
      }
  );
export type System = SystemInput & {
  id: string;
  status?: string;
  evaluation?: { score_version: string; sha256: string; seed: number | null; reviewed: boolean | null };
  execution_models?: Record<string, string>;
  implementation?: {ruleset: string; worker_sha256: string};
  answer_digest?: string;
  health?: SystemHealth;
};
export type SystemHealth = {
  status?: string;
  ready: boolean;
  changed?: boolean;
  id?: string;
  state?: "running" | "queued" | "interrupted" | "done";
  stage?: string;
  started?: number;
  passed_at?: number;
  light?: { state: string; at: number; failures?: number };
  last?: { id?: string; at: number; ok: boolean; hits?: number; elapsed_ms?: number;
    steps?: Probe["steps"]; error?: string | null };
};
export interface Probe {
  ok: boolean;
  steps: { step: string; elapsed_ms: number; ok: boolean; result?: unknown }[];
  memories: string[];
}
export interface Evaluator {
  judge?: "exact_match";
  metrics?: string[];
  answer_model?: string;
  judge_model?: string;
}
export interface Dimension {
  dataset_id: string;
  split_name: string;
}
export interface Launch extends Dimension {
  check_ids?: Record<string, string>;
  name: string;
  system_ids: string[];
  overrides: Record<string, Params>;
  evaluator_config: Evaluator;
}
export interface Progress {
  total: number;
  completed: number;
  failed: number;
}
export interface Run {
  id: string;
  system_id: string;
  system_snapshot: System;
  status: string;
  progress: Progress;
}
export interface Experiment extends Dimension {
  id: string;
  name: string;
  status: string;
  created_at: string;
  runs: Run[];
  evaluator_config: Evaluator;
}
export interface StreamEvent {
  type: string;
  run_id: string;
  timestamp: string;
  message: string;
  status: string;
  case_id?: string;
  case_status?: string;
  level?: string;
  progress: Progress;
}
export interface Scores {
  f1: number | null;
  judge: number | null;
}
type EvidenceMetric = "recall" | "current" | "answer" | "avoid_stale";
export interface Summary extends Progress, Scores {
  diagnostic?: boolean;
  dimensions?: Record<EvidenceMetric,number | null>;
  denominators?: Record<EvidenceMetric,number>;
  judge_all?: number | null;
  unsupported?: number;
  system_id: string;
  name: string;
  category: string | null;
  p50_ms: number | null;
  p95_ms: number | null;
  tokens: number | null;
}
export interface Result {
  audit?: Record<string, unknown>;
  unsupported?: boolean;
  dimensions?: Record<EvidenceMetric,boolean | null>;
  system_id: string;
  status: string;
  prediction?: string;
  retrieved_memories?: unknown[];
  scores?: Scores;
  timing_ms?: Record<string, number>;
  error_message?: string | null;
  judge_reason?: string;
}
export type Case = Omit<Sample, "sessions"> & { results: Result[] };
export interface Client {
  datasets(): Promise<{ items: unknown[]; registered: Dataset[] }>;
  register(data: DatasetInput): Promise<Dataset>;
  checkDataset(data: Record<string, unknown>): Promise<{items: Sample[]; total_cases?: number}>;
  importDataset(data: Record<string, unknown>): Promise<Dataset>;
  dataset(id: string): Promise<Dataset>;
  preview(id: string): Promise<{ items: Sample[] }>;
  samples(id: string, offset: number, q: string): Promise<{
    items: (Omit<Sample, "sessions"> & { position: number })[];
    total: number;
    matched: number;
  }>;
  sample(id: string, position: number): Promise<Sample>;
  split(id: string, data: Omit<Split, "count"> & { count: number | null }): Promise<Split>;
  health(top: Record<string, number>): Promise<{items: Record<string, SystemHealth>, pending: boolean}>;
  checks(data: object): Promise<{accepted: number}>;
  systems(): Promise<{
    items: System[];
    retrieval_trials?: boolean;
    answer_verification?: boolean;
    direct_evidence?: boolean;
    retrieval_defaults?: RetrievalProfile;
    parameter_defaults?: Params;
    retrieval_error?: string;
  }>;
  save(id: string | undefined, data: SystemInput): Promise<System>;
  remove(id: string): Promise<unknown>;
  probe(id: string): Promise<Probe>;
  list(): Promise<{ items: Experiment[] }>;
  launch(data: Launch): Promise<Experiment>;
  detail(id: string): Promise<Experiment>;
  action(id: string, action: "retry-failed" | "cancel"): Promise<Experiment>;
  compare(id: string, byCategory?: boolean): Promise<{ items: Summary[] }>;
  cases(
    id: string,
    query: {
      diff_only: boolean;
      offset: number;
      limit: number;
      category: string;
    },
  ): Promise<{ items: Case[]; total: number }>;
}
