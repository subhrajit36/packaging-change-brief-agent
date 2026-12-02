// Mirrors backend/models.py. Keep in sync.
export type BBox = [number, number, number, number];
export type Origin = "email" | "rule" | "agent" | "user";
export type Confidence = "high" | "med" | "low";
export type Verification = "VERIFIED" | "VERIFIED_SHEET" | "UNVERIFIED" | "NOT_APPLICABLE";
export type RowStatus = "pending" | "needs_review" | "accepted" | "rejected";

export interface Element {
  id: string;
  panel: string;
  label: string;
  kind: "text" | "graphic" | "barcode" | "image";
  text: string | null;
  lines: string[];
  bbox: BBox;
  font: string | null;
  size: number | null;
  hidden: boolean;
  notes: string[];
}

export interface Panel {
  id: string;
  label: string;
  bbox: BBox;
}

export interface ParsedArtwork {
  width: number;
  height: number;
  image_scale: number;
  panels: Panel[];
  elements: Element[];
  dropped: string[];
}

export interface BriefRow {
  id: string;
  element_id: string;
  element: string;
  current_value: string;
  new_value: string;
  location: string;
  bbox: BBox | null;
  reason: string;
  source: string;
  origin: Origin;
  confidence: Confidence;
  verification: Verification;
  verification_note: string | null;
  status: RowStatus;
  warnings: string[];
  edited: boolean;
}

export interface Conflict {
  id: string;
  description: string;
  evidence: string[];
  options: string[];
  origin: Origin;
  resolution: string | null;
  severity: "blocking" | "warning" | "info";
  rule_id: string | null;
  recommendation: string | null;
}

export interface Question {
  id: string;
  question: string;
  why_needed: string;
  blocking: boolean;
  suggested_answers: string[];
  origin: Origin;
  answer: string | null;
  related_elements: string[];
  rule_id: string | null;
}

export interface DoNotChange {
  element_id: string;
  element: string;
  reason: string;
  bbox: BBox | null;
  origin: Origin;
}

export interface LLMCallLog {
  n: number;
  model: string;
  latency_ms: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  stop_reason: string | null;
  tool_calls: string[];
  retries: number;
}

export interface ToolCallLog {
  n: number;
  name: string;
  input: Record<string, unknown>;
  output_summary: string;
  ok: boolean;
  ms: number;
}

export type EventKind =
  | "status" | "thinking" | "tool" | "row" | "conflict" | "question" | "dnc" | "rule" | "warning" | "error" | "done";

export interface AgentEvent {
  seq: number;
  kind: EventKind;
  message: string;
  data: Record<string, unknown> | null;
}

export interface SessionState {
  id: string;
  created_at: string;
  email: string;
  artwork_path: string;
  spec_path: string;
  run_count: number;
  running: boolean;
  provider: string;
  rows: BriefRow[];
  conflicts: Conflict[];
  questions: Question[];
  do_not_change: DoNotChange[];
  events: AgentEvent[];
  llm_calls: LLMCallLog[];
  tool_calls: ToolCallLog[];
  agent_summary: string | null;
  error: string | null;
  finalised: boolean;
}

/** What the artwork viewer should highlight. */
export interface Selection {
  key: string; // row id, "dnc:<element_id>", "el:<element_id>"
  bbox: BBox | null;
}
