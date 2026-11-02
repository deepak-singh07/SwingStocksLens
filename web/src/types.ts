// Shapes of what Spring Boot returns (see api/.../picks/PickStore.java).

export interface RunningJob {
  id: number;
  type: string;
  status: string;
  runId: number | null;
  startedAt: string;
}

export interface Status {
  dataAsOf: string | null;
  runningJob: RunningJob | null;
}

export interface Started {
  jobId: number;
  runId: number | null;
}

export interface RunSummary {
  id: number;
  mode: "swing" | "recovery";
  dataAsOf: string;
  status: "running" | "done" | "failed";
  shortlistSize: number;
  createdAt: string;
  pickCount: number;
}

export interface ShortlistRow {
  symbol: string;
  queriesPassed: string[];
  multiQuery: boolean;
  preScore: number;
  pickId: number | null;
}

export type PickStatus = "open" | "win" | "loss" | "timeout" | "no_data";

export interface PickSummary {
  id: number;
  runId: number;
  symbol: string;
  mode: "swing" | "recovery";
  rank: number;
  pickDate: string;
  entry: number;
  target: number;
  stop: number;
  windowDays: number;
  reason: string | null;
  sector: string | null;
  judgeScore: number | null;
  lowConfidence: boolean;
  provider: string | null;
  model: string | null;
  fallbackReason: string | null;
  status: PickStatus;
  closedOn: string | null;
  daysTaken: number | null;
  maxGainPct: number | null;
  maxDropPct: number | null;
  endReturnPct: number | null;
  rating: number | null;
}

export interface RunDetail extends RunSummary {
  notes: string[] | null;
  shortlist: ShortlistRow[];
  picks: PickSummary[];
}

export interface Signal {
  name: string;
  warning: boolean;
  evidence_ids: string[];
}

export interface Cite {
  id: string;
  value: string | null;
}

export interface PickDetail extends PickSummary {
  thesis: string | null;
  plan: string | null;
  signals: Signal[] | null;
  scoreParts: Record<string, number> | null;
  unsupported: string[] | null;
  judgeNote: string | null;
  caseSynced: boolean;
  evidence: { claim: string; cites: Cite[] }[];
}

export interface ChartPoint {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  ma50: number | null;
  ma200: number | null;
}

// Live events on /api/jobs/{id}/stream (the HLD's event table).
export type JobEventName =
  | "progress"
  | "shortlist_ready"
  | "step_start"
  | "text"
  | "text_reset"
  | "pick_ready"
  | "judge_score"
  | "error"
  | "done"
  | "reconnecting";
