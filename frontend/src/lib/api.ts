export type Severity = "sev0" | "sev1" | "sev2" | "sev3" | "sev4";

export type IncidentStatus =
  | "open"
  | "investigating"
  | "mitigated"
  | "resolved"
  | "closed";

export type ArtifactSourceType =
  | "incident_notes"
  | "logs"
  | "stack_trace"
  | "deployment_notes"
  | "other";

export type RunStatus = "queued" | "running" | "succeeded" | "failed";

export type RunStage =
  | "normalizing_evidence"
  | "extracting_incident_facts"
  | "analyzing_causal_hypotheses"
  | "verifying_citations"
  | "drafting_postmortem"
  | "flagging_unsupported_claims";

export type StageStatus = "running" | "succeeded" | "failed";

// Keep stages visible before the first progress event arrives.
export const RUN_STAGES: ReadonlyArray<{ stage: RunStage; label: string }> = [
  { stage: "normalizing_evidence", label: "Normalizing evidence" },
  { stage: "extracting_incident_facts", label: "Extracting incident facts" },
  { stage: "analyzing_causal_hypotheses", label: "Analyzing causal hypotheses" },
  { stage: "verifying_citations", label: "Verifying citations" },
  { stage: "drafting_postmortem", label: "Drafting postmortem" },
  { stage: "flagging_unsupported_claims", label: "Flagging unsupported claims" },
];

export interface Incident {
  id: string;
  workspace_id: string;
  title: string;
  summary: string | null;
  severity: Severity | null;
  status: IncidentStatus;
  started_at: string | null;
  detected_at: string | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ArtifactLine {
  number: number;
  text: string;
}

export interface Artifact {
  id: string;
  incident_id: string;
  source_type: ArtifactSourceType;
  source_name: string;
  body: string;
  line_count: number;
  included_in_analysis_run: boolean;
  created_at: string;
  updated_at: string;
  lines: ArtifactLine[];
}

export interface ExperimentMetadata {
  pipeline_version: string;
  prompt_version: string;
  model_provider: string;
  retrieval_strategy: string;
  chunking_strategy: string;
  verifier_version: string;
  // Older runs have no recorded budget.
  reasoning_budget: Record<string, number | string> | null;
}

export interface RunStageEvent {
  id: string;
  sequence: number;
  stage: RunStage;
  status: StageStatus;
  attempt: number;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  usage: Record<string, unknown> | null;
  warning_codes: string[];
  error: string | null;
}

export interface AnalysisRun {
  id: string;
  incident_id: string;
  status: RunStatus;
  error: string | null;
  // Set when the causal stage exhausts its repair allowance or budget.
  failure_code: string | null;
  failed_substep: string | null;
  experiment_metadata: ExperimentMetadata;
  artifact_ids: string[];
  stage_events: RunStageEvent[];
  created_at: string;
  updated_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export function isTerminalRunStatus(status: RunStatus): boolean {
  return status === "succeeded" || status === "failed";
}

// Integrity checks the stored line range and snippet.
export type CitationVerifierStatus =
  | "unverified"
  | "verified"
  | "artifact_missing"
  | "line_range_invalid"
  | "snippet_mismatch";

export interface EvidenceRef {
  id: string;
  artifact_id: string;
  source_name: string;
  line_start: number;
  line_end: number;
  snippet: string;
  confidence_score: number;
  verifier_status: CitationVerifierStatus;
}

export type HypothesisReviewStatus = "proposed" | "accepted" | "rejected";

// Support measures whether the cited lines back the claim.
export type ClaimSupportStatus =
  | "unevaluated"
  | "supported"
  | "partial"
  | "unsupported";

export interface ImpactClaim {
  id: string;
  sequence: number;
  description: string;
  assumption: boolean;
  support_status: ClaimSupportStatus;
  support_rationale: string | null;
  evidence_refs: EvidenceRef[];
}

export type RemediationStatus = "proposed" | "accepted" | "rejected" | "deferred";

export type RemediationLinkKind = "causal_factor" | "evidence_gap";

export interface RemediationLink {
  kind: RemediationLinkKind;
  label: string;
  causal_factor_id: string | null;
  causal_factor_role: string | null;
  hypothesis_id: string | null;
  hypothesis_title: string | null;
  evidence_gap_challenge_id: string | null;
  evidence_gap_index: number | null;
  evidence_gap_text: string | null;
}

// Review decisions preserve the generated text and its citations.
export interface ActionItem {
  id: string;
  sequence: number;
  description: string;
  evidence_refs: EvidenceRef[];
  review_status: RemediationStatus;
  decision_rationale: string | null;
  decided_by: string | null;
  decided_by_display: string | null;
  decided_at: string | null;
  link: RemediationLink | null;
}

// Accepting a proposal requires exactly one link target.
export interface RemediationLinkInput {
  kind: RemediationLinkKind;
  causal_factor_id?: string;
  evidence_gap_challenge_id?: string;
  evidence_gap_index?: number;
}

export interface RemediationDecisionInput {
  decision: RemediationStatus;
  rationale?: string;
  link?: RemediationLinkInput;
}

export interface ReviewerNote {
  id: string;
  run_id: string;
  hypothesis_id: string | null;
  body: string;
  created_at: string;
}

// Using a critically challenged mechanism requires a reviewer override.
export type ChallengeSeverity = "critical" | "material" | "minor";

// A counterclaim cites evidence. A gap records what the reviewer still needs.
export interface Counterclaim {
  id: string;
  sequence: number;
  statement: string;
  assumption: boolean;
  evidence_refs: EvidenceRef[];
}

export interface HypothesisChallenge {
  id: string;
  challenged_claim: string;
  severity: ChallengeSeverity;
  counterclaims: Counterclaim[];
  evidence_gaps: string[];
  falsification_tests: string[];
}

export interface RankingRationale {
  support_strength: string;
  counterevidence_severity: string;
  explanatory_coverage: string;
  evidence_gaps: string;
  assumption_dependence: string;
  summary: string;
}

export interface Hypothesis {
  id: string;
  run_id: string;
  // Keep the original generation order for audit.
  rank: number;
  // Use the post-challenge rank for display.
  advisory_rank: number | null;
  ranking_rationale: RankingRationale | null;
  leading_but_critically_challenged: boolean;
  // Expansion can add a candidate after the initial builder pass.
  origin: "initial" | "proposed";
  title: string;
  summary: string;
  assumption: boolean;
  review_status: HypothesisReviewStatus;
  support_status: ClaimSupportStatus;
  support_rationale: string | null;
  unknowns: string[];
  validation_steps: string[];
  supporting_evidence: EvidenceRef[];
  contradicting_evidence: EvidenceRef[];
  action_items: ActionItem[];
  reviewer_notes: ReviewerNote[];
  challenge: HypothesisChallenge | null;
}

export interface TimelineEvent {
  id: string;
  sequence: number;
  normalized_ts: string | null;
  original_ts_text: string | null;
  uncertain: boolean;
  description: string;
  evidence_refs: EvidenceRef[];
}

export interface Postmortem {
  id: string;
  run_id: string;
  incident_title: string;
  incident_severity: string | null;
  summary: string;
  lessons_learned: string[];
  // Insufficient evidence leaves the report provisional.
  evidence_sufficiency: "sufficient" | "insufficient";
  evidence_gaps: string[];
  next_validation_steps: string[];
  conclusion_status: "provisional" | "finalized" | "disputed" | "superseded";
  composer_version: string;
  timeline: TimelineEvent[];
  impact_claims: ImpactClaim[];
  hypotheses: Hypothesis[];
  conclusion: RootCauseConclusion | null;
  created_at: string;
}

// Finalize one mechanism with optional triggers and amplifiers.
export type CausalRole = "failure_mechanism" | "trigger" | "amplifying_condition";

export interface CausalFactor {
  id: string;
  role: CausalRole;
  hypothesis_id: string;
  title: string;
  summary: string;
  support_status: ClaimSupportStatus;
  advisory_rank: number | null;
  supporting_evidence: EvidenceRef[];
  partial_support_acknowledgment: string | null;
  critical_challenge_override: string | null;
  challenge: HypothesisChallenge | null;
}

export interface HumanAssumption {
  id: string;
  statement: string;
  created_at: string;
}

export interface ConclusionDiscrepancy {
  id: string;
  conclusion_id: string;
  run_id: string;
  explanation: string;
  raised_by: string;
  raised_by_display: string | null;
  created_at: string;
}

// Keep historical conclusions navigable after a reviewer supersedes them.
export interface SupersededLink {
  id: string;
  run_id: string;
  incident_id: string;
  summary: string;
  finalized_by: string;
  finalized_by_display: string | null;
  finalized_at: string;
  disputed: boolean;
  discrepancies: ConclusionDiscrepancy[];
}

export interface RootCauseConclusion {
  id: string;
  run_id: string;
  incident_id: string;
  summary: string;
  finalized_by: string;
  finalized_by_display: string | null;
  finalized_at: string;
  failure_mechanism: CausalFactor;
  triggers: CausalFactor[];
  amplifying_conditions: CausalFactor[];
  human_assumptions: HumanAssumption[];
  disputed: boolean;
  discrepancies: ConclusionDiscrepancy[];
  supersedes: SupersededLink | null;
  superseded_by: SupersededLink | null;
  history: SupersededLink[];
  authoritative: boolean;
  created_at: string;
}

export interface CausalFactorInput {
  hypothesis_id: string;
  role: CausalRole;
  partial_support_acknowledgment?: string;
  critical_challenge_override?: string;
}

// Audit exports retain unsupported claims with their review labels.
export type ExportMode = "clean" | "audit";

export interface MarkdownExport {
  run_id: string;
  mode: ExportMode;
  filename: string;
  markdown: string;
}

export interface ScenarioSummary {
  id: string;
  title: string;
  severity: Severity | null;
  summary: string | null;
  ambiguity_notes: string | null;
  evaluation_tags: string[];
  expected_hypothesis_families: string[];
  evidence_count: number;
}

export interface ScenarioSeedResult {
  scenario_id: string;
  incident_id: string;
  run_id: string;
  run_status: RunStatus;
}

export interface EvaluationCheck {
  name: string;
  passed: boolean;
  detail: string;
}

// Judge scores are advisory. Source integrity is checked independently.
export interface JudgeScores {
  scores: Record<string, number>;
  overall: number;
  rationale: string;
}

export type AnalysisMode = "multi_pass" | "builder_only" | "incident";

export type EvaluationKind = "scenario" | "incident";

export interface EvaluationRun {
  id: string;
  evaluation_kind: EvaluationKind;
  // Only real incident evaluations carry these IDs.
  incident_id: string | null;
  analysis_run_id: string | null;
  scenario_id: string;
  scenario_title: string;
  status: string;
  analysis_run_status: RunStatus;
  analysis_mode: AnalysisMode;
  passed: boolean;
  experiment_metadata: ExperimentMetadata;
  check_suite_version: string;
  judge_version: string | null;
  citation_total: number;
  citation_verified: number;
  model_calls: number;
  total_tokens: number;
  latency_ms: number;
  checks: EvaluationCheck[];
  warning_code_counts: Record<string, number>;
  judge_scores: JudgeScores | null;
  error: string | null;
  created_at: string;
}

export interface RetrievalTraceChunk {
  chunk_id: string;
  artifact_id: string;
  sequence: number;
  line_start: number;
  line_end: number;
  // A retrieved chunk can remain uncited.
  cited: boolean;
}

export interface RetrievalTrace {
  id: string;
  sequence: number;
  role: string;
  substep: string;
  query: string;
  strategy_version: string;
  chunk_count: number;
  cited_count: number;
  chunks: RetrievalTraceChunk[];
}

export interface ModelCallRecord {
  id: string;
  sequence: number;
  role: string;
  substep: string;
  prompt_version: string;
  schema_version: string;
  // Deterministic roles record a version and have no provider token usage.
  model_identity: string;
  input_hash: string | null;
  output_hash: string | null;
  usage: Record<string, unknown> | null;
  outcome: string;
  structured_output: Record<string, unknown> | null;
  retrieval_trace_id: string | null;
  created_at: string;
}

export interface RunDiagnostics {
  run_id: string;
  model_call_records: ModelCallRecord[];
  retrieval_traces: RetrievalTrace[];
}

export interface IncidentCreate {
  title: string;
  summary?: string | null;
  severity?: Severity | null;
}

export interface IncidentUpdate {
  status?: IncidentStatus;
  severity?: Severity | null;
  summary?: string | null;
}

export interface ArtifactInput {
  source_type: ArtifactSourceType;
  source_name: string;
  body: string;
}

export interface RetrievalBudgetArtifactBreakdown {
  artifact_id: string;
  source_name: string;
  source_type: ArtifactSourceType | string;
  line_count: number;
  chunk_count: number;
  exceeds_limit: boolean;
}

export interface RetrievalBudgetExceededDetail {
  code: "retrieval_budget_exceeded";
  message: string;
  budget: string;
  limit: number;
  actual_chunks: number;
  chunking_strategy: string;
  artifacts: RetrievalBudgetArtifactBreakdown[];
}

export function isRetrievalBudgetExceededDetail(
  detail: unknown,
): detail is RetrievalBudgetExceededDetail {
  if (typeof detail !== "object" || detail === null) {
    return false;
  }
  const record = detail as Record<string, unknown>;
  return (
    record.code === "retrieval_budget_exceeded" &&
    typeof record.message === "string" &&
    typeof record.limit === "number" &&
    typeof record.actual_chunks === "number" &&
    Array.isArray(record.artifacts)
  );
}

export interface CitedLine {
  source: string;
  line: number;
}

// A cited observation that passed the code checks of the Finding Gate.
export interface Finding {
  id: string;
  statement: string;
  // Null if no cited line has a time.
  start: string | null;
  end: string | null;
  cited_lines: CitedLine[];
}

// A part of the cause, with the ids of its Findings.
export interface RecordedFactor {
  statement: string;
  findings: string[];
}

export interface CausalChain {
  mechanism: RecordedFactor;
  trigger: RecordedFactor | null;
  amplifying_conditions: RecordedFactor[];
  symptoms: string[];
  // True if no cited line with a comparable time shows the cause before the first symptom.
  late_cause: boolean;
}

export interface RecordedHypothesis {
  component: string;
  fault_category: string;
  onset_time: string;
  statement: string;
  cited_lines: CitedLine[];
  causal_chain: CausalChain | null;
}

export type InvestigationSummary = {
  id: string;
  saved_at: string;
  step_count: number;
  tool_call_count: number;
  duration_s: number;
} & (
  | { status: "concluded"; result: RecordedHypothesis }
  | { status: "inconclusive"; result: { reason: string } }
  | { status: "failed"; result: { code: string; reason: string } }
);

export interface InvestigationStep {
  turn: {
    text: string;
    // A malformed input stays as the text that the model wrote.
    tool_calls: Array<{ name: string; input: Record<string, unknown> | string }>;
    model_calls: Array<{ attempt: number; error_code: string | null; error_message: string }>;
  };
  // A call that a limit stopped has no result.
  results: Array<{ text: string; is_error: boolean }>;
  // Seconds from the start: when the turn arrived, then when each call ended.
  times_s: number[];
}

export type Investigation = InvestigationSummary & {
  limits: { tool_calls: number; seconds: number };
  steps: InvestigationStep[];
  findings: Finding[];
};

export interface InvestigationList {
  investigations: InvestigationSummary[];
  unreadable: string[];
}

// The server attaches the API token when forwarding these requests.
const API_BASE = "/bff";
const SESSION_ENDPOINT = `${API_BASE}/session`;
const SESSION_LOCK_NAME = "postmortem-workspace-session";
const SESSION_REQUIRED_HEADER = "x-postmortem-session-required";

export class ApiError extends Error {
  readonly status: number;
  readonly detail?: unknown;

  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

let sessionReady = false;
let sessionPromise: Promise<void> | null = null;

async function bootstrapSession(): Promise<void> {
  const res = await fetch(SESSION_ENDPOINT, {
    method: "POST",
    credentials: "same-origin",
    cache: "no-store",
  });
  if (!res.ok) {
    const parsed = await parseApiError(res);
    throw new ApiError(res.status, parsed.message, parsed.detail);
  }
  sessionReady = true;
}

export async function ensureSession(options: { force?: boolean } = {}): Promise<void> {
  if (options.force) {
    sessionReady = false;
  }
  if (sessionReady) {
    return;
  }
  if (!sessionPromise) {
    const run = async () => {
      if (sessionReady) {
        return;
      }
      if (typeof navigator !== "undefined" && navigator.locks) {
        await navigator.locks.request(SESSION_LOCK_NAME, async () => {
          if (sessionReady) {
            return;
          }
          await bootstrapSession();
        });
      } else {
        await bootstrapSession();
      }
    };

    sessionPromise = run().finally(() => {
      sessionPromise = null;
    });
  }
  await sessionPromise;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  await ensureSession();

  const send = () => {
    const headers = new Headers(init.headers);
    headers.set("Content-Type", "application/json");
    return fetch(`${API_BASE}${path}`, {
      ...init,
      headers,
      credentials: "same-origin",
    });
  };

  let res = await send();

  if (res.status === 401 && res.headers.get(SESSION_REQUIRED_HEADER) === "1") {
    await ensureSession({ force: true });
    res = await send();
  }

  if (!res.ok) {
    const parsed = await parseApiError(res);
    throw new ApiError(res.status, parsed.message, parsed.detail);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

async function parseApiError(
  res: Response,
): Promise<{ message: string; detail?: unknown }> {
  try {
    const data = await res.json();
    const detail =
      data && typeof data === "object"
        ? (data as { detail?: unknown }).detail
        : undefined;
    if (typeof detail === "string") {
      return { message: detail, detail };
    }
    if (Array.isArray(detail) && detail[0]?.msg) {
      return { message: String(detail[0].msg), detail };
    }
    if (detail && typeof detail === "object") {
      const msg = (detail as { message?: unknown }).message;
      if (typeof msg === "string" && msg.trim().length > 0) {
        return { message: msg, detail };
      }
      return { message: `Request failed (${res.status})`, detail };
    }
  } catch {
    // Fall back to the HTTP status text for non-JSON errors.
  }
  return { message: `Request failed (${res.status})` };
}

export const api = {
  listIncidents(): Promise<Incident[]> {
    return request<Incident[]>("/api/incidents");
  },

  getIncident(id: string): Promise<Incident> {
    return request<Incident>(`/api/incidents/${id}`);
  },

  listScenarios(): Promise<ScenarioSummary[]> {
    return request<ScenarioSummary[]>("/api/scenarios");
  },

  seedScenario(scenarioId: string): Promise<ScenarioSeedResult> {
    return request<ScenarioSeedResult>(`/api/scenarios/${scenarioId}/seed`, {
      method: "POST",
    });
  },

  listInvestigations(): Promise<InvestigationList> {
    return request<InvestigationList>("/api/investigations");
  },

  getInvestigation(id: string): Promise<Investigation> {
    return request<Investigation>(`/api/investigations/${encodeURIComponent(id)}`);
  },

  listEvaluations(): Promise<EvaluationRun[]> {
    return request<EvaluationRun[]>("/api/evaluations");
  },

  runEvaluations(scenarioId?: string): Promise<EvaluationRun[]> {
    return request<EvaluationRun[]>("/api/evaluations", {
      method: "POST",
      body: JSON.stringify(scenarioId ? { scenario_id: scenarioId } : {}),
    });
  },

  getIncidentEvaluation(
    incidentId: string,
    runId: string,
  ): Promise<EvaluationRun | null> {
    return request<EvaluationRun | null>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}/evaluation`,
    );
  },

  runIncidentEvaluation(incidentId: string, runId: string): Promise<EvaluationRun> {
    return request<EvaluationRun>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}/evaluation`,
      { method: "POST" },
    );
  },

  createIncident(payload: IncidentCreate): Promise<Incident> {
    return request<Incident>("/api/incidents", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateIncident(id: string, payload: IncidentUpdate): Promise<Incident> {
    return request<Incident>(`/api/incidents/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  deleteIncident(id: string): Promise<void> {
    return request<void>(`/api/incidents/${id}`, {
      method: "DELETE",
    });
  },

  listArtifacts(incidentId: string): Promise<Artifact[]> {
    return request<Artifact[]>(`/api/incidents/${incidentId}/artifacts`);
  },

  createArtifact(incidentId: string, payload: ArtifactInput): Promise<Artifact> {
    return request<Artifact>(`/api/incidents/${incidentId}/artifacts`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  replaceArtifact(
    incidentId: string,
    artifactId: string,
    payload: ArtifactInput,
  ): Promise<Artifact> {
    return request<Artifact>(
      `/api/incidents/${incidentId}/artifacts/${artifactId}`,
      { method: "PUT", body: JSON.stringify(payload) },
    );
  },

  deleteArtifact(incidentId: string, artifactId: string): Promise<void> {
    return request<void>(`/api/incidents/${incidentId}/artifacts/${artifactId}`, {
      method: "DELETE",
    });
  },

  listAnalysisRuns(incidentId: string): Promise<AnalysisRun[]> {
    return request<AnalysisRun[]>(`/api/incidents/${incidentId}/analysis-runs`);
  },

  getAnalysisRun(incidentId: string, runId: string): Promise<AnalysisRun> {
    return request<AnalysisRun>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}`,
    );
  },

  listRunTimeline(incidentId: string, runId: string): Promise<TimelineEvent[]> {
    return request<TimelineEvent[]>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}/timeline`,
    );
  },

  startAnalysisRun(
    incidentId: string,
    payload: { artifact_ids?: string[] | null } = {},
  ): Promise<AnalysisRun> {
    return request<AnalysisRun>(`/api/incidents/${incidentId}/analysis-runs`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  listRunImpactClaims(incidentId: string, runId: string): Promise<ImpactClaim[]> {
    return request<ImpactClaim[]>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}/impact`,
    );
  },

  listRunHypotheses(incidentId: string, runId: string): Promise<Hypothesis[]> {
    return request<Hypothesis[]>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}/hypotheses`,
    );
  },

  reviewHypothesis(
    incidentId: string,
    runId: string,
    hypothesisId: string,
    decision: HypothesisReviewStatus,
  ): Promise<Hypothesis> {
    return request<Hypothesis>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}/hypotheses/${hypothesisId}/review`,
      { method: "POST", body: JSON.stringify({ decision }) },
    );
  },

  addReviewerNote(
    incidentId: string,
    runId: string,
    payload: { body: string; hypothesis_id?: string | null },
  ): Promise<ReviewerNote> {
    return request<ReviewerNote>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}/review-notes`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  },

  getRunDiagnostics(incidentId: string, runId: string): Promise<RunDiagnostics> {
    return request<RunDiagnostics>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}/diagnostics`,
    );
  },

  getRunPostmortem(incidentId: string, runId: string): Promise<Postmortem> {
    return request<Postmortem>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}/postmortem`,
    );
  },

  getRunConclusion(
    incidentId: string,
    runId: string,
  ): Promise<RootCauseConclusion> {
    return request<RootCauseConclusion>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}/conclusion`,
    );
  },

  finalizeRunConclusion(
    incidentId: string,
    runId: string,
    payload: {
      summary: string;
      factors: CausalFactorInput[];
      human_assumptions?: string[];
    },
  ): Promise<RootCauseConclusion> {
    return request<RootCauseConclusion>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}/conclusion`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  },

  listIncidentDisputedConclusions(incidentId: string): Promise<RootCauseConclusion[]> {
    return request<RootCauseConclusion[]>(
      `/api/incidents/${incidentId}/disputed-conclusions`,
    );
  },

  supersedeRunConclusion(
    incidentId: string,
    runId: string,
    payload: {
      summary: string;
      factors: CausalFactorInput[];
      human_assumptions?: string[];
      supersedes_conclusion_id: string;
      discrepancy_id: string;
    },
  ): Promise<RootCauseConclusion> {
    return request<RootCauseConclusion>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}/conclusion/supersede`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  },

  raiseConclusionDiscrepancy(
    incidentId: string,
    runId: string,
    payload: { explanation: string },
  ): Promise<ConclusionDiscrepancy> {
    return request<ConclusionDiscrepancy>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}/conclusion/discrepancies`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  },

  listRunRemediation(incidentId: string, runId: string): Promise<ActionItem[]> {
    return request<ActionItem[]>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}/remediation`,
    );
  },

  decideRunRemediation(
    incidentId: string,
    runId: string,
    actionItemId: string,
    payload: RemediationDecisionInput,
  ): Promise<ActionItem> {
    return request<ActionItem>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}/remediation/${actionItemId}/decision`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  },

  exportRunPostmortem(
    incidentId: string,
    runId: string,
    mode: ExportMode,
  ): Promise<MarkdownExport> {
    return request<MarkdownExport>(
      `/api/incidents/${incidentId}/analysis-runs/${runId}/postmortem/export`,
      { method: "POST", body: JSON.stringify({ mode }) },
    );
  },
};
