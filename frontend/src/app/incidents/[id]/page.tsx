"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import {
  ChangeEvent,
  createContext,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  api,
  ApiError,
  isRetrievalBudgetExceededDetail,
  isTerminalRunStatus,
  RUN_STAGES,
  type ActionItem,
  type AnalysisRun,
  type Artifact,
  type ArtifactSourceType,
  type CausalFactor,
  type CausalFactorInput,
  type CausalRole,
  type ChallengeSeverity,
  type ConclusionDiscrepancy,
  type ClaimSupportStatus,
  type EvaluationRun,
  type EvidenceRef,
  type ExportMode,
  type HumanAssumption,
  type Hypothesis,
  type RemediationDecisionInput,
  type RemediationLinkInput,
  type RemediationStatus,
  type HypothesisChallenge,
  type HypothesisReviewStatus,
  type ImpactClaim,
  type Incident,
  type IncidentStatus,
  type ModelCallRecord,
  type Postmortem,
  type RankingRationale,
  type RetrievalTrace,
  type RootCauseConclusion,
  type SupersededLink,
  type RunDiagnostics,
  type RunStage,
  type RunStageEvent,
  type RunStatus,
  type StageStatus,
  type TimelineEvent,
} from "@/lib/api";
import {
  ARTIFACT_SOURCE_TYPES,
  SeverityBadge,
  SourceTypeBadge,
  StatusBadge,
} from "../_components/badges";
import {
  AnalysisEvidenceSelector,
  RetrievalBudgetErrorPanel,
} from "../_components/AnalysisEvidenceSelector";
import { GLOSSARY, InfoTip, Tip } from "../_components/InfoTip";

type FocusedEvidence = {
  artifactId: string;
  lineStart: number;
  lineEnd: number;
};

type ArtifactMutationResult =
  | { status: "saved"; artifact: Artifact; refreshError?: Error }
  | { status: "failed"; error: Error };

type ArtifactDeleteResult =
  | { status: "deleted"; refreshError?: Error }
  | { status: "failed"; error: Error };

export default function IncidentOverviewPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const id = params.id;
  const [incident, setIncident] = useState<Incident | null>(null);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [selectedArtifactId, setSelectedArtifactId] = useState<string | null>(null);
  const [focusedEvidence, setFocusedEvidence] = useState<FocusedEvidence | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [artifactError, setArtifactError] = useState<Error | null>(null);
  const [isLoadingArtifacts, setIsLoadingArtifacts] = useState(false);
  const [isDeletingIncident, setIsDeletingIncident] = useState(false);
  const [deleteIncidentError, setDeleteIncidentError] = useState<string | null>(null);

  useEffect(() => {
    if (!id) {
      return;
    }

    let active = true;
    setIncident(null);
    setArtifacts([]);
    setSelectedArtifactId(null);
    setFocusedEvidence(null);
    setError(null);
    setArtifactError(null);
    setDeleteIncidentError(null);
    setIsLoadingArtifacts(true);

    Promise.all([api.getIncident(id), api.listArtifacts(id)])
      .then(([incidentItem, artifactItems]) => {
        if (!active) {
          return;
        }
        setIncident(incidentItem);
        setArtifacts(artifactItems);
        setSelectedArtifactId((current) => current ?? artifactItems[0]?.id ?? null);
      })
      .catch((err: Error) => {
        if (active) {
          setError(err);
        }
      })
      .finally(() => {
        if (active) {
          setIsLoadingArtifacts(false);
        }
      });

    return () => {
      active = false;
    };
  }, [id]);

  const selectedArtifact = useMemo(
    () => artifacts.find((artifact) => artifact.id === selectedArtifactId) ?? artifacts[0] ?? null,
    [artifacts, selectedArtifactId],
  );

  async function reloadArtifacts(
    nextSelectedId?: string | null,
  ): Promise<{ ok: true } | { ok: false; error: Error }> {
    if (!id) {
      return { ok: false, error: new Error("Missing incident ID") };
    }
    setArtifactError(null);
    setIsLoadingArtifacts(true);
    try {
      const items = await api.listArtifacts(id);
      setArtifacts(items);
      setSelectedArtifactId(nextSelectedId ?? items[0]?.id ?? null);
      setFocusedEvidence(null);
      return { ok: true };
    } catch (err) {
      const loadError = err instanceof Error ? err : new Error("Failed to load artifacts");
      setArtifactError(loadError);
      return { ok: false, error: loadError };
    } finally {
      setIsLoadingArtifacts(false);
    }
  }

  async function addArtifact(payload: {
    source_type: ArtifactSourceType;
    source_name: string;
    body: string;
  }): Promise<ArtifactMutationResult> {
    if (!id) {
      const missingIdError = new Error("Missing incident ID");
      setArtifactError(missingIdError);
      return { status: "failed", error: missingIdError };
    }
    setArtifactError(null);
    let artifact: Artifact;
    try {
      artifact = await api.createArtifact(id, payload);
    } catch (err) {
      const createError = err instanceof Error ? err : new Error("Failed to add artifact");
      setArtifactError(createError);
      return { status: "failed", error: createError };
    }

    setArtifacts((current) => {
      const exists = current.some((item) => item.id === artifact.id);
      return exists
        ? current.map((item) => (item.id === artifact.id ? artifact : item))
        : [...current, artifact];
    });
    setSelectedArtifactId(artifact.id);
    setFocusedEvidence(null);

    const refresh = await reloadArtifacts(artifact.id);
    if (!refresh.ok) {
      setArtifactError(
        new Error(
          `Saved "${artifact.source_name}", but failed to refresh the evidence list: ${refresh.error.message}`,
        ),
      );
      return { status: "saved", artifact, refreshError: refresh.error };
    }
    return { status: "saved", artifact };
  }

  async function replaceArtifact(
    artifactId: string,
    payload: { source_type: ArtifactSourceType; source_name: string; body: string },
  ): Promise<ArtifactMutationResult> {
    if (!id) {
      const missingIdError = new Error("Missing incident ID");
      setArtifactError(missingIdError);
      return { status: "failed", error: missingIdError };
    }
    setArtifactError(null);
    let artifact: Artifact;
    try {
      artifact = await api.replaceArtifact(id, artifactId, payload);
    } catch (err) {
      const replaceError = err instanceof Error ? err : new Error("Failed to replace artifact");
      setArtifactError(replaceError);
      return { status: "failed", error: replaceError };
    }

    setArtifacts((current) =>
      current.map((item) => (item.id === artifact.id ? artifact : item)),
    );
    setSelectedArtifactId(artifact.id);
    setFocusedEvidence(null);

    const refresh = await reloadArtifacts(artifact.id);
    if (!refresh.ok) {
      setArtifactError(
        new Error(
          `Saved "${artifact.source_name}", but failed to refresh the evidence list: ${refresh.error.message}`,
        ),
      );
      return { status: "saved", artifact, refreshError: refresh.error };
    }
    return { status: "saved", artifact };
  }

  async function deleteArtifact(artifactId: string): Promise<ArtifactDeleteResult> {
    if (!id) {
      const missingIdError = new Error("Missing incident ID");
      setArtifactError(missingIdError);
      return { status: "failed", error: missingIdError };
    }
    setArtifactError(null);
    try {
      await api.deleteArtifact(id, artifactId);
    } catch (err) {
      const deleteError = err instanceof Error ? err : new Error("Failed to delete artifact");
      setArtifactError(deleteError);
      return { status: "failed", error: deleteError };
    }

    setArtifacts((current) => current.filter((item) => item.id !== artifactId));
    setSelectedArtifactId((current) => (current === artifactId ? null : current));
    setFocusedEvidence((current) => (current?.artifactId === artifactId ? null : current));

    const refresh = await reloadArtifacts(null);
    if (!refresh.ok) {
      setArtifactError(
        new Error(
          `Deleted evidence, but failed to refresh the evidence list: ${refresh.error.message}`,
        ),
      );
      return { status: "deleted", refreshError: refresh.error };
    }
    return { status: "deleted" };
  }

  async function deleteIncident() {
    if (!incident || !window.confirm(`Delete "${incident.title}"?`)) {
      return;
    }
    setIsDeletingIncident(true);
    setDeleteIncidentError(null);
    try {
      await api.deleteIncident(incident.id);
      router.push("/incidents");
    } catch (err) {
      setDeleteIncidentError(err instanceof Error ? err.message : "Failed to delete incident");
    } finally {
      setIsDeletingIncident(false);
    }
  }

  function focusEvidence(ref: EvidenceRef) {
    setSelectedArtifactId(ref.artifact_id);
    setFocusedEvidence({
      artifactId: ref.artifact_id,
      lineStart: ref.line_start,
      lineEnd: ref.line_end,
    });
  }

  if (!incident && !error) {
    return <DetailSkeleton />;
  }

  if (error) {
    return (
      <div className="card-padded shadow-[inset_2px_0_0_#dc2626]">
        <h3 className="flex items-center gap-2 text-sm font-medium text-stone-900">
          <span className="badge-dot bg-red-500" aria-hidden="true" />
          Failed to load incident
        </h3>
        <p className="mt-1 text-sm text-red-700">{error.message}</p>
        <Link href="/incidents" className="button-secondary mt-4">
          Back to all incidents
        </Link>
      </div>
    );
  }

  if (!incident) {
    return null;
  }

  return (
    <div className="space-y-12">
      <header className="space-y-5">
        <Link
          href="/incidents"
          className="inline-flex items-center gap-2 text-sm text-stone-500 transition-colors hover:text-stone-900"
        >
          <Icon name="arrow-left" />
          Back to all incidents
        </Link>

        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-stone-200 pb-5">
          <div className="min-w-0 space-y-3">
            <h1 className="page-title">{incident.title}</h1>
            <div className="flex flex-wrap items-center gap-3">
              <SeverityBadge severity={incident.severity} />
              <StatusControl incident={incident} onUpdated={setIncident} />
              <span className="meta">
                Created{" "}
                <time dateTime={incident.created_at}>{formatTimestamp(incident.created_at)}</time>
              </span>
            </div>
          </div>
          <button
            type="button"
            className="button-danger"
            disabled={isDeletingIncident}
            onClick={() => {
              void deleteIncident();
            }}
          >
            {isDeletingIncident ? "Deleting…" : "Delete incident"}
          </button>
        </div>

        {deleteIncidentError && (
          <p className="flex items-center gap-2 text-sm text-red-700">
            <Icon name="alert-circle" className="text-red-600" />
            {deleteIncidentError}
          </p>
        )}

        {incident.summary && (
          <div className="max-w-3xl">
            <p className="label mb-1">Summary</p>
            <p className="text-[15px] leading-relaxed text-stone-700">{incident.summary}</p>
          </div>
        )}
      </header>

      <Section
        title="Evidence"
        description="Logs, notes and traces. Every line has a fixed number that claims can cite."
      >
        <EvidenceManager
          artifacts={artifacts}
          selectedArtifact={selectedArtifact}
          selectedArtifactId={selectedArtifact?.id ?? null}
          isLoading={isLoadingArtifacts}
          error={artifactError}
          focusedEvidence={
            focusedEvidence?.artifactId === selectedArtifact?.id ? focusedEvidence : null
          }
          onSelect={(artifactId) => {
            setSelectedArtifactId(artifactId);
            setFocusedEvidence(null);
          }}
          onAdd={addArtifact}
          onReplace={replaceArtifact}
          onDelete={deleteArtifact}
        />
      </Section>

      <Section
        title="Analysis runs"
        description="Choose the evidence for a run. Included evidence locks, so its line numbers stay fixed for citations."
      >
        <AnalysisRuns
          incidentId={id}
          artifacts={artifacts}
          onRunStarted={async () => {
            await reloadArtifacts(selectedArtifactId);
          }}
          onFocusEvidence={focusEvidence}
        />
      </Section>

      <Section title="Postmortem" description="Drafted from evidence with line-level citations.">
        <p className="max-w-3xl text-sm leading-relaxed text-stone-600">
          Each succeeded analysis run above drafts a structured postmortem: summary, timeline,
          impact, ranked hypotheses, remediation and open questions. Open a run to review it and
          export it as clean or audit Markdown.
        </p>
      </Section>
    </div>
  );
}

// Reviewers advance incident status independently of analysis runs.
const INCIDENT_STATUS_OPTIONS: IncidentStatus[] = [
  "open",
  "investigating",
  "mitigated",
  "resolved",
  "closed",
];

function StatusControl({
  incident,
  onUpdated,
}: {
  incident: Incident;
  onUpdated: (incident: Incident) => void;
}) {
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function changeStatus(status: IncidentStatus) {
    if (status === incident.status) {
      return;
    }
    setIsSaving(true);
    setError(null);
    try {
      const updated = await api.updateIncident(incident.id, { status });
      onUpdated(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update status");
    } finally {
      setIsSaving(false);
    }
  }

  return (
    <span className="inline-flex items-center gap-2">
      <StatusBadge status={incident.status} />
      <select
        aria-label="Incident status"
        value={incident.status}
        disabled={isSaving}
        onChange={(event) => void changeStatus(event.target.value as IncidentStatus)}
        className="h-7 w-auto rounded-md border-stone-200 py-0 pl-2 pr-7 text-xs text-stone-700 disabled:opacity-60"
      >
        {INCIDENT_STATUS_OPTIONS.map((status) => (
          <option key={status} value={status}>
            {status}
          </option>
        ))}
      </select>
      {isSaving && <Spinner />}
      {error && <span className="text-xs text-red-700">{error}</span>}
    </span>
  );
}

function DetailSkeleton() {
  return (
    <div className="space-y-5" aria-busy="true">
      <div className="h-4 w-32 rounded bg-stone-100" />
      <div className="space-y-3 border-b border-stone-200 pb-5">
        <div className="h-9 w-2/3 rounded-md bg-stone-100" />
        <div className="flex gap-2">
          <div className="h-5 w-12 rounded-[5px] bg-stone-100" />
          <div className="h-5 w-20 rounded-[5px] bg-stone-100" />
          <div className="h-5 w-32 rounded-[5px] bg-stone-100" />
        </div>
      </div>
      <div className="max-w-3xl space-y-2">
        <div className="h-3 w-full rounded bg-stone-100" />
        <div className="h-3 w-5/6 rounded bg-stone-100" />
      </div>
    </div>
  );
}

function EvidenceManager({
  artifacts,
  selectedArtifact,
  selectedArtifactId,
  isLoading,
  error,
  focusedEvidence,
  onSelect,
  onAdd,
  onReplace,
  onDelete,
}: {
  artifacts: Artifact[];
  selectedArtifact: Artifact | null;
  selectedArtifactId: string | null;
  isLoading: boolean;
  error: Error | null;
  focusedEvidence: FocusedEvidence | null;
  onSelect: (artifactId: string) => void;
  onAdd: (payload: {
    source_type: ArtifactSourceType;
    source_name: string;
    body: string;
  }) => Promise<ArtifactMutationResult>;
  onReplace: (
    artifactId: string,
    payload: { source_type: ArtifactSourceType; source_name: string; body: string },
  ) => Promise<ArtifactMutationResult>;
  onDelete: (artifactId: string) => Promise<ArtifactDeleteResult>;
}) {
  const [sourceType, setSourceType] = useState<ArtifactSourceType>("incident_notes");
  const [sourceName, setSourceName] = useState("");
  const [body, setBody] = useState("");
  const [replaceDraft, setReplaceDraft] = useState<{ artifactId: string; body: string } | null>(
    null,
  );
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isReplacing, setIsReplacing] = useState(false);
  const [deletingArtifactId, setDeletingArtifactId] = useState<string | null>(null);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulkStatus, setBulkStatus] = useState<{
    succeeded: number;
    processed: number;
    total: number;
    failures: Array<{ name: string; reason: string }>;
  } | null>(null);

  const isMutating = isSubmitting || isReplacing || deletingArtifactId !== null || bulkBusy;
  const replaceBody = selectedArtifact
    ? replaceDraft?.artifactId === selectedArtifact.id
      ? replaceDraft.body
      : selectedArtifact.body
    : "";

  async function submitArtifact() {
    if (isMutating || !sourceName.trim() || !body.trim()) {
      return;
    }
    setIsSubmitting(true);
    try {
      const result = await onAdd({
        source_type: sourceType,
        source_name: sourceName.trim(),
        body,
      });
      if (result.status === "saved") {
        setSourceName("");
        setBody("");
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  async function submitReplacement() {
    if (!selectedArtifact || isMutating) {
      return;
    }
    setIsReplacing(true);
    try {
      const result = await onReplace(selectedArtifact.id, {
        source_type: selectedArtifact.source_type,
        source_name: selectedArtifact.source_name,
        body: replaceBody,
      });
      if (result.status === "saved") {
        setReplaceDraft(null);
      }
    } finally {
      setIsReplacing(false);
    }
  }

  async function removeSelected() {
    if (!selectedArtifact || isMutating) {
      return;
    }
    const targetId = selectedArtifact.id;
    setDeletingArtifactId(targetId);
    try {
      const result = await onDelete(targetId);
      if (result.status === "deleted") {
        setReplaceDraft((current) => (current?.artifactId === targetId ? null : current));
      }
    } finally {
      setDeletingArtifactId(null);
    }
  }

  async function handleFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []);
    // Clearing the input lets the user select the same file again.
    event.target.value = "";
    if (files.length === 0 || isMutating) {
      return;
    }
    // Let the reviewer edit a single file before adding it.
    if (files.length === 1) {
      const file = files[0];
      setBulkStatus(null);
      try {
        const text = await file.text();
        setSourceName(file.name);
        setBody(text);
        setSourceType(inferSourceType(file.name));
      } catch (err) {
        setBulkStatus({
          succeeded: 0,
          processed: 1,
          total: 1,
          failures: [
            {
              name: file.name,
              reason: err instanceof Error ? err.message : "Could not read file",
            },
          ],
        });
      }
      return;
    }
    // For a batch, infer each file’s type from its name.
    setBulkBusy(true);
    setBulkStatus({ succeeded: 0, processed: 0, total: files.length, failures: [] });
    const failures: Array<{ name: string; reason: string }> = [];
    let succeeded = 0;
    let processed = 0;
    try {
      for (const file of files) {
        try {
          const text = await file.text();
          if (!text.trim()) {
            failures.push({ name: file.name, reason: "File is empty" });
          } else {
            const result = await onAdd({
              source_type: inferSourceType(file.name),
              source_name: file.name,
              body: text,
            });
            if (result.status === "saved") {
              succeeded += 1;
            } else {
              failures.push({ name: file.name, reason: result.error.message });
            }
          }
        } catch (err) {
          failures.push({
            name: file.name,
            reason: err instanceof Error ? err.message : "Failed to upload file",
          });
        } finally {
          processed += 1;
          setBulkStatus({
            succeeded,
            processed,
            total: files.length,
            failures: [...failures],
          });
        }
      }
    } finally {
      setBulkBusy(false);
    }
  }

  const replaceDirty = !!selectedArtifact && replaceBody !== selectedArtifact.body;
  const isLocked = !!selectedArtifact?.included_in_analysis_run;

  return (
    <div className="space-y-6">
      <form
        className="card overflow-hidden"
        onSubmit={(event) => {
          event.preventDefault();
          void submitArtifact();
        }}
      >
        <div className="flex items-center justify-between gap-4 border-b border-stone-200 px-5 py-3">
          <h3 className="text-sm font-medium text-stone-900">Add evidence</h3>
          <span className="text-xs text-stone-500">Paste text, or upload one or more files</span>
        </div>
        <div className="grid gap-5 p-5 md:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
          <div className="space-y-4">
            <label className="block space-y-2">
              <span className="text-sm font-medium text-stone-700">Source type</span>
              <select
                value={sourceType}
                onChange={(event) => setSourceType(event.target.value as ArtifactSourceType)}
              >
                {ARTIFACT_SOURCE_TYPES.map((source) => (
                  <option key={source.value} value={source.value}>
                    {source.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="block space-y-2">
              <span className="text-sm font-medium text-stone-700">Source name</span>
              <input
                value={sourceName}
                onChange={(event) => setSourceName(event.target.value)}
                placeholder="api-errors.log"
                required
              />
            </label>

            <label className="block space-y-2">
              <span className="text-sm font-medium text-stone-700">Upload files</span>
              <input
                type="file"
                multiple
                accept=".log,.txt,.md,.json,.csv,text/*"
                disabled={isMutating}
                onChange={(event) => {
                  void handleFiles(event);
                }}
              />
              <span className="block text-xs leading-5 text-stone-500">
                One file opens in the editor first. Several files are added at once.{" "}
                <span className="font-mono">.log .txt .md .json .csv</span>
              </span>
              {bulkStatus && (
                <div
                  className={`space-y-1 text-xs ${
                    bulkBusy
                      ? "text-stone-500"
                      : bulkStatus.failures.length
                        ? "text-red-700"
                        : "text-emerald-700"
                  }`}
                >
                  <span className="flex items-center gap-2">
                    {bulkBusy && <Spinner />}
                    {bulkBusy
                      ? `Uploading ${bulkStatus.processed} of ${bulkStatus.total}…`
                      : bulkStatus.failures.length
                        ? `Added ${bulkStatus.succeeded} of ${bulkStatus.total} files (${bulkStatus.failures.length} failed).`
                        : `Added all ${bulkStatus.total} files.`}
                  </span>
                  {bulkStatus.failures.length > 0 && (
                    <ul className="list-disc space-y-1 pl-4">
                      {bulkStatus.failures.map((failure, index) => (
                        <li key={`${failure.name}-${index}`}>
                          <span className="font-medium">{failure.name}</span>: {failure.reason}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </label>
          </div>

          <div className="flex flex-col">
            <label className="flex flex-1 flex-col space-y-2">
              <span className="text-sm font-medium text-stone-700">Artifact text</span>
              <textarea
                value={body}
                onChange={(event) => setBody(event.target.value)}
                rows={10}
                className="flex-1 font-mono text-[13px] leading-6"
                placeholder="Paste notes, logs, a stack trace or deploy notes"
                required
              />
            </label>
            <div className="mt-4 flex flex-wrap items-center gap-3">
              <button
                type="submit"
                disabled={isMutating || !sourceName.trim() || !body.trim()}
                className="button-primary"
              >
                {isSubmitting ? "Adding…" : "Add evidence"}
              </button>
              {isLoading && (
                <span className="inline-flex items-center gap-2 text-sm text-stone-500">
                  <Spinner /> Loading evidence…
                </span>
              )}
              {error && (
                <span className="inline-flex items-center gap-2 text-sm text-red-700">
                  <Icon name="alert-circle" className="text-red-600" />
                  {error.message}
                </span>
              )}
            </div>
          </div>
        </div>
      </form>

      {artifacts.length === 0 && !isLoading && (
        <div className="rounded-xl border border-dashed border-stone-300 px-5 py-10 text-center">
          <h3 className="text-sm font-medium text-stone-900">No evidence yet</h3>
          <p className="mt-1 text-sm text-stone-600">
            Add a log, a note or a trace above. Each line gets a number you can cite.
          </p>
        </div>
      )}

      {artifacts.length > 0 && (
        <div className="grid gap-4 lg:grid-cols-[minmax(240px,300px)_minmax(0,1fr)]">
          <aside className="card self-start overflow-hidden">
            <div className="flex items-baseline justify-between gap-2 border-b border-stone-200 px-5 py-3">
              <p className="text-sm font-medium text-stone-900">Artifacts</p>
              <span className="meta">{artifacts.length}</span>
            </div>
            <ul className="divide-y divide-stone-100">
              {artifacts.map((artifact) => {
                const active = artifact.id === selectedArtifactId;
                return (
                  <li key={artifact.id}>
                    <button
                      type="button"
                      onClick={() => onSelect(artifact.id)}
                      aria-current={active ? "true" : undefined}
                      className={`block w-full px-5 py-3 text-left transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ink-500/40 ${
                        active
                          ? "bg-stone-100 shadow-[inset_2px_0_0_#2f4ea3]"
                          : "hover:bg-stone-50"
                      }`}
                    >
                      <span className="block truncate text-sm font-medium text-stone-900">
                        {artifact.source_name}
                      </span>
                      <span className="mt-1 flex items-center gap-2 text-xs text-stone-500">
                        <SourceTypeBadge sourceType={artifact.source_type} />
                        <span className="font-mono tabular-nums">{artifact.line_count} lines</span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </aside>

          {selectedArtifact && (
            <div className="min-w-0 space-y-4">
              <div className="card overflow-hidden">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-stone-200 px-5 py-3">
                  <div className="min-w-0">
                    <h3 className="truncate font-mono text-sm font-medium text-stone-900">
                      {selectedArtifact.source_name}
                    </h3>
                    <p className="mt-1 flex items-center gap-3 text-xs text-stone-500">
                      <SourceTypeBadge sourceType={selectedArtifact.source_type} />
                      <span className="font-mono tabular-nums">
                        {selectedArtifact.line_count} lines
                      </span>
                      {isLocked && (
                        <span className="inline-flex items-center gap-1 text-amber-700">
                          <Icon name="lock" size={14} className="text-amber-600" />
                          Locked · in analysis
                        </span>
                      )}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      void removeSelected();
                    }}
                    disabled={isMutating || isLocked}
                    className="button-danger"
                  >
                    {deletingArtifactId === selectedArtifact.id ? "Deleting…" : "Delete"}
                  </button>
                </div>
                <LineViewer artifact={selectedArtifact} focusedEvidence={focusedEvidence} />
              </div>

              <form
                className="card overflow-hidden"
                onSubmit={(event) => {
                  event.preventDefault();
                  void submitReplacement();
                }}
              >
                <div className="flex items-center justify-between border-b border-stone-200 px-5 py-3">
                  <h3 className="text-sm font-medium text-stone-900">Edit evidence</h3>
                  {replaceDirty && !isLocked && (
                    <span className="inline-flex items-center gap-2 text-xs text-amber-700">
                      <span className="badge-dot bg-amber-500" aria-hidden="true" />
                      Unsaved changes
                    </span>
                  )}
                </div>
                <div className="space-y-4 p-5">
                  <label className="block space-y-2">
                    <span className="text-sm font-medium text-stone-700">Replacement text</span>
                    <textarea
                      value={replaceBody}
                      onChange={(event) =>
                        setReplaceDraft({
                          artifactId: selectedArtifact.id,
                          body: event.target.value,
                        })
                      }
                      rows={6}
                      disabled={isLocked}
                      className="font-mono text-[13px] leading-6 disabled:cursor-not-allowed disabled:bg-stone-50 disabled:text-stone-500"
                    />
                  </label>
                  <div className="flex items-center gap-3">
                    <button
                      type="submit"
                      disabled={
                        isMutating || isLocked || !replaceBody.trim() || !replaceDirty
                      }
                      className="button-primary"
                    >
                      {isReplacing ? "Replacing…" : "Replace evidence"}
                    </button>
                    {isLocked && (
                      <span className="text-xs text-stone-500">
                        An analysis run includes this artifact, so it is locked
                      </span>
                    )}
                  </div>
                </div>
              </form>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function LineViewer({
  artifact,
  focusedEvidence,
}: {
  artifact: Artifact;
  focusedEvidence: FocusedEvidence | null;
}) {
  useEffect(() => {
    if (!focusedEvidence) {
      return;
    }
    document
      .getElementById(`artifact-${artifact.id}-line-${focusedEvidence.lineStart}`)
      ?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [artifact.id, focusedEvidence]);

  return (
    <div className="scroll-area max-h-[28rem] overflow-auto">
      <table className="w-full border-collapse font-mono text-[13px] tabular-nums">
        <tbody>
          {artifact.lines.map((line) => {
            const isFocused =
              focusedEvidence !== null &&
              line.number >= focusedEvidence.lineStart &&
              line.number <= focusedEvidence.lineEnd;
            return (
              <tr
                id={`artifact-${artifact.id}-line-${line.number}`}
                key={line.number}
                className="group border-b border-stone-100 last:border-b-0"
              >
                <th
                  scope="row"
                  className={`w-14 select-none border-r border-stone-200 py-1 pl-3 pr-3 text-right align-top text-xs leading-6 tabular-nums ${
                    isFocused
                      ? "line-cited bg-amber-100/70 font-medium text-ink-700"
                      : "bg-stone-50 font-normal text-stone-400 group-hover:text-stone-600"
                  }`}
                >
                  {line.number}
                </th>
                <td
                  className={`whitespace-pre-wrap break-words px-4 py-1 align-top leading-6 ${
                    isFocused
                      ? "bg-amber-50 text-stone-900"
                      : "text-stone-700 transition-colors group-hover:bg-stone-50"
                  }`}
                >
                  {line.text || " "}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function inferSourceType(filename: string): ArtifactSourceType {
  const lower = filename.toLowerCase();
  if (lower.includes("stack") || lower.endsWith(".trace")) {
    return "stack_trace";
  }
  if (lower.includes("deploy") || lower.includes("release")) {
    return "deployment_notes";
  }
  if (lower.endsWith(".log") || lower.includes("log")) {
    return "logs";
  }
  return "incident_notes";
}

function AnalysisRuns({
  incidentId,
  artifacts,
  onRunStarted,
  onFocusEvidence,
}: {
  incidentId: string;
  artifacts: Artifact[];
  onRunStarted: () => void | Promise<void>;
  onFocusEvidence: (ref: EvidenceRef) => void;
}) {
  const queryClient = useQueryClient();
  const runsKey = ["analysis-runs", incidentId];
  const selectorCardRef = useRef<HTMLDivElement | null>(null);
  const [deselectedIds, setDeselectedIds] = useState<Set<string>>(() => new Set());

  useEffect(() => {
    setDeselectedIds(new Set());
  }, [incidentId]);

  useEffect(() => {
    const activeIds = new Set(artifacts.map((artifact) => artifact.id));
    setDeselectedIds((current) => {
      let changed = false;
      const next = new Set<string>();
      for (const id of current) {
        if (activeIds.has(id)) {
          next.add(id);
        } else {
          changed = true;
        }
      }
      return changed ? next : current;
    });
  }, [artifacts]);

  const selectedIds = useMemo(
    () => artifacts.filter((artifact) => !deselectedIds.has(artifact.id)).map((a) => a.id),
    [artifacts, deselectedIds],
  );

  const runsQuery = useQuery<AnalysisRun[]>({
    queryKey: runsKey,
    queryFn: () => api.listAnalysisRuns(incidentId),
    enabled: !!incidentId,
    refetchInterval: (query) => {
      const data = query.state.data;
      const hasActive = !!data && data.some((run) => !isTerminalRunStatus(run.status));
      return hasActive ? 1500 : false;
    },
  });

  const startMutation = useMutation({
    mutationFn: (artifactIds: string[]) =>
      api.startAnalysisRun(incidentId, { artifact_ids: artifactIds }),
    onSuccess: async () => {
      // Refetch after starting a run so the evidence lock is visible too.
      await queryClient.invalidateQueries({ queryKey: runsKey });
      await onRunStarted();
    },
  });

  function toggleArtifact(artifactId: string) {
    setDeselectedIds((current) => {
      const next = new Set(current);
      if (next.has(artifactId)) {
        next.delete(artifactId);
      } else {
        next.add(artifactId);
      }
      return next;
    });
  }

  function selectAllArtifacts() {
    setDeselectedIds(new Set());
  }

  function clearArtifactSelection() {
    setDeselectedIds(new Set(artifacts.map((artifact) => artifact.id)));
  }

  function deselectArtifacts(artifactIds: string[]) {
    setDeselectedIds((current) => {
      const next = new Set(current);
      for (const id of artifactIds) {
        next.add(id);
      }
      return next;
    });
  }

  function scrollToSelector() {
    selectorCardRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  const runs = runsQuery.data ?? [];
  const canStart = artifacts.length > 0 && selectedIds.length > 0 && !startMutation.isPending;
  const budgetErrorDetail =
    startMutation.error instanceof ApiError &&
    isRetrievalBudgetExceededDetail(startMutation.error.detail)
      ? startMutation.error.detail
      : null;
  const fallbackError = budgetErrorDetail
    ? null
    : (startMutation.error as Error | null) ?? (runsQuery.error as Error | null) ?? null;

  return (
    <div className="space-y-4">
      <div ref={selectorCardRef} className="card-padded space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="text-sm font-medium text-stone-900">Run analysis on selected evidence</p>
            <p className="mt-1 text-sm text-stone-600">
              {artifacts.length === 0
                ? "Add at least one piece of evidence before you start a run."
                : "A run locks the selected artifacts, so their line numbers stay fixed."}
            </p>
          </div>
          <div className="flex items-center gap-3">
            {runs.length > 0 && (
              <button
                type="button"
                onClick={() => runsQuery.refetch()}
                disabled={runsQuery.isFetching}
                className="button-secondary"
              >
                {runsQuery.isFetching ? "Refreshing…" : "Refresh status"}
              </button>
            )}
            <button
              type="button"
              onClick={() => startMutation.mutate(selectedIds)}
              disabled={!canStart}
              className="button-primary"
            >
              {startMutation.isPending ? "Starting…" : "Start analysis run"}
            </button>
          </div>
        </div>

        {artifacts.length > 0 && (
          <AnalysisEvidenceSelector
            artifacts={artifacts}
            selectedIds={selectedIds}
            disabled={startMutation.isPending}
            onToggle={toggleArtifact}
            onSelectAll={selectAllArtifacts}
            onClearSelection={clearArtifactSelection}
          />
        )}
      </div>

      {budgetErrorDetail && (
        <RetrievalBudgetErrorPanel
          detail={budgetErrorDetail}
          selectedIds={selectedIds}
          onDeselectArtifacts={deselectArtifacts}
          onRetryWithSelected={() => startMutation.mutate(selectedIds)}
          isRetrying={startMutation.isPending}
        />
      )}

      {fallbackError && (
        <p className="flex items-center gap-2 text-sm text-red-700">
          <Icon name="alert-circle" className="text-red-600" />
          {fallbackError.message}
        </p>
      )}

      {runs.length === 0 ? (
        <div className="rounded-xl border border-dashed border-stone-300 px-5 py-10 text-center">
          <h3 className="text-sm font-medium text-stone-900">No analysis runs yet</h3>
          <p className="mt-1 text-sm text-stone-600">
            Start a run to lock the selected evidence and follow its progress here.
          </p>
        </div>
      ) : (
        <ul className="space-y-4">
          {runs.map((run) => (
            <li key={run.id}>
              <RunStatusCard
                incidentId={incidentId}
                run={run}
                onFocusEvidence={onFocusEvidence}
                onAdjustSelection={scrollToSelector}
              />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function RunStatusCard({
  incidentId,
  run,
  onFocusEvidence,
  onAdjustSelection,
}: {
  incidentId: string;
  run: AnalysisRun;
  onFocusEvidence: (ref: EvidenceRef) => void;
  onAdjustSelection?: () => void;
}) {
  const eventsByStage = new Map<RunStage, RunStageEvent>();
  // Sequence numbers identify the latest attempt even if events arrive out of order.
  for (const event of run.stage_events) {
    const current = eventsByStage.get(event.stage);
    if (!current || event.sequence > current.sequence) {
      eventsByStage.set(event.stage, event);
    }
  }
  const isPolling = !isTerminalRunStatus(run.status);

  const [toggleCommand, setToggleCommand] = useState<ToggleCommand>(null);
  const toggleNonce = useRef(0);
  const setAllSections = (open: boolean) => {
    toggleNonce.current += 1;
    setToggleCommand({ open, nonce: toggleNonce.current });
  };

  return (
    <div className="card overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-stone-200 px-5 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <RunStatusBadge status={run.status} />
          <span className="text-xs text-stone-500">
            <span className="font-mono tabular-nums">
              {run.artifact_ids.length} artifact{run.artifact_ids.length === 1 ? "" : "s"}
            </span>
            <span className="text-stone-300"> · </span>
            <Tip text="The version of the analysis pipeline that produced this run. Recorded so results stay comparable as the pipeline evolves.">
              <span className="cursor-help font-mono underline decoration-stone-300 decoration-dotted underline-offset-2">
                {run.experiment_metadata.pipeline_version}
              </span>
            </Tip>
            {run.experiment_metadata.reasoning_budget && (
              <>
                <span className="text-stone-300"> · </span>
                <Tip text="A safety cap on how much work the causal-analysis step may do: at most this many model calls per role, so the cost of a run stays predictable.">
                  <span className="cursor-help font-mono tabular-nums underline decoration-stone-300 decoration-dotted underline-offset-2">
                    ≤ {run.experiment_metadata.reasoning_budget.max_calls_per_role} calls / role
                  </span>
                </Tip>
              </>
            )}
          </span>
          {isPolling && (
            <span className="inline-flex items-center gap-2 text-xs text-stone-500">
              <Spinner /> Updating…
            </span>
          )}
        </div>
        <span className="meta">
          Started <time dateTime={run.created_at}>{formatTimestamp(run.created_at)}</time>
        </span>
      </div>

      {run.error && (
        <div className="border-b border-stone-200 px-5 py-4 text-sm text-stone-700 shadow-[inset_2px_0_0_#dc2626]">
          {run.failure_code && (
            <div className="mb-1 flex flex-wrap items-center gap-3">
              <span className="inline-flex items-center gap-2 text-sm font-medium text-red-700">
                <span className="badge-dot bg-red-500" aria-hidden="true" />
                {failureCodeLabel(run.failure_code)}
              </span>
              {run.failed_substep && (
                <span className="meta">at {run.failed_substep}</span>
              )}
            </div>
          )}
          <p>{run.error}</p>
          {run.failure_code === "budget_exhausted" && (
            <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-stone-200 bg-stone-50 px-4 py-3 text-stone-700">
              <p className="max-w-2xl text-xs leading-relaxed">
                {typeof run.experiment_metadata.reasoning_budget?.max_retrieval_chunks_per_role ===
                  "number" && (
                  <>
                    Allowed retrieval budget:{" "}
                    {run.experiment_metadata.reasoning_budget.max_retrieval_chunks_per_role}{" "}
                    chunks per role.{" "}
                  </>
                )}
                Deselect oversized artifacts in the evidence selector above, then start a new run.
                You do not need to reload or recreate the incident. Earlier runs and locked
                evidence stay as they are for the audit trail.
              </p>
              {onAdjustSelection && (
                <button
                  type="button"
                  onClick={onAdjustSelection}
                  className="button-secondary h-8 shrink-0 px-3 text-xs"
                >
                  Review evidence selection
                </button>
              )}
            </div>
          )}
          {run.failure_code === "server_restarted" && (
            <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-stone-200 bg-stone-50 px-4 py-3 text-stone-700">
              <p className="max-w-2xl text-xs leading-relaxed">
                This run stopped because the server restarted before it finished. Completed stage
                outputs and locked evidence are kept below. Polling has stopped, so you can review
                the completed evidence and start a new run when you are ready.
              </p>
              {onAdjustSelection && (
                <button
                  type="button"
                  onClick={onAdjustSelection}
                  className="button-secondary h-8 shrink-0 px-3 text-xs"
                >
                  Review evidence selection
                </button>
              )}
            </div>
          )}
        </div>
      )}

      <ol className="divide-y divide-stone-100">
        {RUN_STAGES.map(({ stage, label }, index) => {
          const event = eventsByStage.get(stage);
          return (
            <li key={stage} className="flex h-10 items-center justify-between gap-3 px-5">
              <div className="flex min-w-0 items-center gap-3">
                <span className="w-4 text-right font-mono text-xs tabular-nums text-stone-400">
                  {index + 1}
                </span>
                <span className="flex w-4 shrink-0 items-center justify-center">
                  <StageStatusIcon status={event?.status} />
                </span>
                <span className="truncate text-sm text-stone-800">{label}</span>
                {event && event.attempt > 1 && (
                  <span className="meta text-amber-700">retried</span>
                )}
                {event?.warning_codes.map((code) => (
                  <StageWarningBadge key={code} code={code} />
                ))}
              </div>
              <span className="meta shrink-0 text-stone-400">
                <StageTiming event={event} />
              </span>
            </li>
          );
        })}
      </ol>

      {run.status === "failed" &&
        (eventsByStage.get("extracting_incident_facts")?.status === "succeeded" ||
          eventsByStage.get("analyzing_causal_hypotheses")?.status === "succeeded") && (
          <SectionToggleContext.Provider value={toggleCommand}>
            {eventsByStage.get("extracting_incident_facts")?.status === "succeeded" && (
              <>
                <RunTimeline
                  incidentId={incidentId}
                  runId={run.id}
                  onFocusEvidence={onFocusEvidence}
                />
                <RunImpact
                  incidentId={incidentId}
                  runId={run.id}
                  onFocusEvidence={onFocusEvidence}
                />
              </>
            )}
            {eventsByStage.get("analyzing_causal_hypotheses")?.status === "succeeded" && (
              <RunHypotheses
                incidentId={incidentId}
                runId={run.id}
                onFocusEvidence={onFocusEvidence}
              />
            )}
          </SectionToggleContext.Provider>
        )}

      {run.status === "succeeded" && (
        <SectionToggleContext.Provider value={toggleCommand}>
          <div className="flex items-center justify-end gap-4 border-t border-stone-200 px-5 py-2">
            <button
              type="button"
              onClick={() => setAllSections(true)}
              className="text-xs font-medium text-stone-500 transition-colors hover:text-stone-900"
            >
              Expand all
            </button>
            <button
              type="button"
              onClick={() => setAllSections(false)}
              className="text-xs font-medium text-stone-500 transition-colors hover:text-stone-900"
            >
              Collapse all
            </button>
          </div>
          <RunTimeline incidentId={incidentId} runId={run.id} onFocusEvidence={onFocusEvidence} />
          <RunImpact incidentId={incidentId} runId={run.id} onFocusEvidence={onFocusEvidence} />
          <RunHypotheses incidentId={incidentId} runId={run.id} onFocusEvidence={onFocusEvidence} />
          <RunConclusion incidentId={incidentId} runId={run.id} onFocusEvidence={onFocusEvidence} />
          <RunRemediation incidentId={incidentId} runId={run.id} onFocusEvidence={onFocusEvidence} />
          <RunPostmortem incidentId={incidentId} runId={run.id} />
          <RunEvaluationPanel incidentId={incidentId} runId={run.id} />
          <RunDiagnosticsPanel incidentId={incidentId} runId={run.id} />
        </SectionToggleContext.Provider>
      )}
    </div>
  );
}

function RunPostmortem({ incidentId, runId }: { incidentId: string; runId: string }) {
  const [exportError, setExportError] = useState<string | null>(null);
  const [pendingMode, setPendingMode] = useState<ExportMode | null>(null);

  const postmortemQuery = useQuery<Postmortem>({
    queryKey: ["run-postmortem", incidentId, runId],
    queryFn: () => api.getRunPostmortem(incidentId, runId),
  });

  async function exportMarkdown(mode: ExportMode) {
    setExportError(null);
    setPendingMode(mode);
    try {
      const result = await api.exportRunPostmortem(incidentId, runId, mode);
      const expectedFilename = `postmortem-${runId}-${mode}.md`;
      const expectedModeLine = `**Export mode:** ${mode}`;
      if (
        result.mode !== mode ||
        result.filename !== expectedFilename ||
        !result.markdown.includes(expectedModeLine)
      ) {
        throw new Error(
          `Export response did not match the requested ${mode} mode. Please retry.`,
        );
      }
      downloadMarkdown(result.filename, result.markdown);
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "Export failed");
    } finally {
      setPendingMode(null);
    }
  }

  if (postmortemQuery.isPending) {
    return (
      <div className="flex items-center gap-2 border-t border-stone-200 px-5 py-3 text-xs text-stone-500">
        <Spinner /> Loading postmortem…
      </div>
    );
  }

  if (postmortemQuery.isError) {
    return (
      <div className="border-t border-stone-200 px-5 py-3 text-xs text-red-700">
        Postmortem could not be loaded
      </div>
    );
  }

  const postmortem = postmortemQuery.data;
  const insufficient = postmortem.evidence_sufficiency === "insufficient";
  const provisional = postmortem.conclusion_status === "provisional";
  const disputed = postmortem.conclusion_status === "disputed";
  const superseded = postmortem.conclusion_status === "superseded";

  return (
    <CollapsibleSection title="Postmortem">
      <div className="flex flex-wrap items-center justify-between gap-3 px-5 pt-1">
        <div className="flex flex-wrap items-center gap-4 text-xs">
          {disputed && <StateText tone="danger">Disputed, not authoritative</StateText>}
          {superseded && <StateText tone="neutral">Superseded, not authoritative</StateText>}
          {insufficient && <StateText tone="warning">Insufficient evidence</StateText>}
          <p className="text-xs text-stone-500">
            Clean export omits unsupported claims and assumptions. Audit export keeps them,
            labeled, for review.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void exportMarkdown("clean")}
            disabled={pendingMode !== null}
            className="button-secondary"
          >
            {pendingMode === "clean" ? "Exporting…" : "Export clean"}
          </button>
          <button
            type="button"
            onClick={() => void exportMarkdown("audit")}
            disabled={pendingMode !== null}
            className="button-secondary"
          >
            {pendingMode === "audit" ? "Exporting…" : "Export audit"}
          </button>
        </div>
      </div>

      {exportError && (
        <p className="mx-5 mt-3 flex items-center gap-2 text-xs text-red-700">
          <Icon name="alert-circle" size={14} className="text-red-600" />
          {exportError}
        </p>
      )}

      <div className="space-y-5 p-5">
        {provisional && (
          <div className="flex items-start gap-3 rounded-lg border border-stone-200 bg-stone-50 px-4 py-3">
            <Icon name="info" className="mt-0.5 text-stone-500" />
            <div>
              <h4 className="text-sm font-medium text-stone-900">
                Draft: Root cause not finalized
              </h4>
              <p className="mt-1 text-xs leading-relaxed text-stone-600">
                This is an automated provisional postmortem. It presents hypotheses and
                uncertainty for review; no root cause has been established. Only a human
                reviewer finalizes a root cause conclusion.
              </p>
            </div>
          </div>
        )}
        {insufficient && (
          <div className="space-y-4 border-l-2 border-amber-500 py-1 pl-4">
            <div>
              <h4 className="flex items-center gap-2 text-sm font-medium text-stone-900">
                <Icon name="alert-triangle" className="text-amber-600" />
                Insufficient evidence — no confident root cause asserted
              </h4>
              <p className="mt-1 text-xs leading-relaxed text-stone-600">
                The evidence is too sparse to support a postmortem. The system asks for more
                evidence instead of a guess. The source evidence, the timeline and any
                assumptions stay below for review.
              </p>
            </div>
            {postmortem.evidence_gaps.length > 0 && (
              <BulletGroup label="What's missing" items={postmortem.evidence_gaps} />
            )}
            {postmortem.next_validation_steps.length > 0 && (
              <BulletGroup label="Suggested next evidence" items={postmortem.next_validation_steps} />
            )}
          </div>
        )}
        <p className="max-w-3xl text-sm leading-relaxed text-stone-800">{postmortem.summary}</p>
        {postmortem.lessons_learned.length > 0 && (
          <BulletGroup label="Open questions" items={postmortem.lessons_learned} />
        )}
      </div>
    </CollapsibleSection>
  );
}

// Real incident evaluations have no reference answer. The judge uses the incident evidence.
function RunEvaluationPanel({ incidentId, runId }: { incidentId: string; runId: string }) {
  const [open, setOpen] = useState(false);
  const queryClient = useQueryClient();
  const evalQuery = useQuery<EvaluationRun | null>({
    queryKey: ["run-evaluation", incidentId, runId],
    queryFn: () => api.getIncidentEvaluation(incidentId, runId),
    enabled: open,
  });

  const runEval = useMutation({
    mutationFn: () => api.runIncidentEvaluation(incidentId, runId),
    onSuccess: (row) => {
      queryClient.setQueryData(["run-evaluation", incidentId, runId], row);
    },
  });

  const evaluation = evalQuery.data ?? null;

  return (
    <CollapsibleSection
      title="Evaluation"
      defaultOpen={false}
      onOpenChange={setOpen}
      right={
        <span
          className="meta cursor-help"
          title="Grades the trust floor, which needs no ground truth. A real incident has no reference postmortem, so the scenario-expectation checks do not run. A reference-free judge runs only when a model is configured."
        >
          floor + reference-free
        </span>
      }
    >
      <div className="space-y-4 px-5 pb-5 pt-1">
        <p className="max-w-3xl text-xs leading-relaxed text-stone-500">
          Grades this run against the deterministic trust floor: exact citations, required
          sections, a chronological timeline, competing hypotheses, a complete advisory ranking,
          every hypothesis challenged, and a supported leader. A real incident has no ground-truth
          reference, so the scenario-expectation checks do not run. When a model is configured, a
          reference-free judge scores groundedness, consistency and honesty against this
          run&apos;s own cited evidence. It never scores whether the root cause is objectively
          correct.
        </p>

        <div className="flex items-center gap-3">
          <button
            type="button"
            className="button-secondary h-8 px-3 text-xs"
            disabled={runEval.isPending}
            onClick={() => runEval.mutate()}
          >
            {runEval.isPending ? (
              <>
                <Spinner /> Evaluating…
              </>
            ) : evaluation ? (
              "Re-run evaluation"
            ) : (
              "Run evaluation"
            )}
          </button>
          {evaluation && (
            <span className="meta">
              Last evaluated{" "}
              <time dateTime={evaluation.created_at}>{formatTimestamp(evaluation.created_at)}</time>
            </span>
          )}
        </div>

        {runEval.isError && (
          <p className="text-xs text-red-700">
            {runEval.error instanceof Error ? runEval.error.message : "Evaluation failed"}
          </p>
        )}

        {evalQuery.isPending && open && (
          <p className="flex items-center gap-2 text-xs text-stone-500">
            <Spinner /> Loading evaluation…
          </p>
        )}

        {!evaluation && !evalQuery.isPending && !runEval.isPending && (
          <p className="text-xs text-stone-500">
            Not evaluated yet. Run the evaluation to grade this run against the trust floor.
          </p>
        )}

        {evaluation && (
          <div className="rounded-lg border border-stone-200 bg-white">
            <div className="flex items-center justify-between gap-3 border-b border-stone-200 px-4 py-3">
              <span className="text-sm font-medium text-stone-900">Deterministic floor</span>
              {evaluation.passed ? (
                <StateText tone="success">Passing</StateText>
              ) : (
                <StateText tone="danger">Failing</StateText>
              )}
            </div>

            <ul className="divide-y divide-stone-100">
              {evaluation.checks.map((check) => (
                <li key={check.name} className="flex items-start gap-3 px-4 py-2 text-xs">
                  <Icon
                    name={check.passed ? "check" : "x"}
                    size={14}
                    className={`mt-0.5 ${check.passed ? "text-emerald-600" : "text-red-600"}`}
                    label={check.passed ? "Passed" : "Failed"}
                  />
                  <span className="shrink-0 font-mono text-stone-800">{check.name}</span>
                  <span className="text-stone-500">{check.detail}</span>
                </li>
              ))}
            </ul>

            <dl className="grid grid-cols-2 gap-4 border-t border-stone-200 px-4 py-4 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)]">
              <div>
                <dt className="label">Citation validity</dt>
                <dd
                  className={`mt-1 font-mono text-xl tabular-nums ${
                    evaluation.citation_total > 0 &&
                    evaluation.citation_verified === evaluation.citation_total
                      ? "text-emerald-700"
                      : "text-stone-900"
                  }`}
                >
                  {evaluation.citation_verified}/{evaluation.citation_total} verified
                </dd>
              </div>
              <div>
                <dt className="label">Model calls</dt>
                <dd className="mt-1 font-mono text-sm tabular-nums text-stone-900">
                  {evaluation.model_calls}
                </dd>
              </div>
              <div>
                <dt className="label">Judge (reference-free)</dt>
                {evaluation.judge_scores ? (
                  <dd className="mt-1 font-mono text-sm tabular-nums text-stone-900">
                    {evaluation.judge_scores.overall.toFixed(2)} / 5
                  </dd>
                ) : (
                  <dd
                    className="mt-1 cursor-help text-sm text-stone-500"
                    title="No model configured, so the reference-free judge did not run. The deterministic floor still stands."
                  >
                    Not scored
                  </dd>
                )}
              </div>
            </dl>

            {evaluation.judge_scores && (
              <div className="space-y-3 border-t border-stone-200 px-4 py-4">
                <p className="text-xs leading-relaxed text-stone-500">
                  Reference-free judge: scored against this run&apos;s own cited evidence, not a
                  gold answer. It grades groundedness, consistency and honesty, not correctness.
                </p>
                <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-xs text-stone-600">
                  {Object.entries(evaluation.judge_scores.scores).map(([key, score]) => (
                    <div key={key} className="flex items-center justify-between gap-2">
                      <dt>{key.replace(/_/g, " ")}</dt>
                      <dd className="font-mono tabular-nums text-stone-900">{score} / 5</dd>
                    </div>
                  ))}
                </dl>
                {evaluation.judge_scores.rationale && (
                  <blockquote className="border-l-2 border-stone-200 pl-3 text-xs leading-relaxed text-stone-600">
                    “{evaluation.judge_scores.rationale}”
                  </blockquote>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </CollapsibleSection>
  );
}

function RunDiagnosticsPanel({
  incidentId,
  runId,
}: {
  incidentId: string;
  runId: string;
}) {
  const [open, setOpen] = useState(false);
  const diagnosticsQuery = useQuery<RunDiagnostics>({
    queryKey: ["run-diagnostics", incidentId, runId],
    queryFn: () => api.getRunDiagnostics(incidentId, runId),
    enabled: open,
  });

  const tracesById = useMemo(() => {
    const map = new Map<string, RetrievalTrace>();
    for (const trace of diagnosticsQuery.data?.retrieval_traces ?? []) {
      map.set(trace.id, trace);
    }
    return map;
  }, [diagnosticsQuery.data]);

  return (
    <CollapsibleSection
      title="Run diagnostics"
      defaultOpen={false}
      onOpenChange={setOpen}
      right={
        <span
          className="meta cursor-help"
          title="Restricted reasoning and retrieval provenance: versions, token usage, hashes and retrieved evidence. No prompts, raw responses or artifact text."
        >
          Restricted
        </span>
      }
    >
      <div className="space-y-5 px-5 pb-5 pt-1">
        <p className="max-w-3xl text-xs leading-relaxed text-stone-500">
          How the causal analysis reasoned: one record per reasoning-role call, and the evidence
          each role retrieved. Only references and hashes are stored. Prompts, raw responses and
          artifact text are not.
        </p>

        {diagnosticsQuery.isPending && (
          <p className="flex items-center gap-2 text-xs text-stone-500">
            <Spinner /> Loading diagnostics…
          </p>
        )}
        {diagnosticsQuery.isError && (
          <p className="text-xs text-red-700">Diagnostics could not be loaded</p>
        )}

        {diagnosticsQuery.data && (
          <>
            <div className="space-y-2">
              <p className="text-sm font-medium text-stone-900">
                Model calls ·{" "}
                <span className="font-mono text-xs font-normal tabular-nums text-stone-500">
                  {diagnosticsQuery.data.model_call_records.length}
                </span>
              </p>
              <ul className="divide-y divide-stone-100 rounded-lg border border-stone-200 bg-white">
                {diagnosticsQuery.data.model_call_records.map((record) => (
                  <li key={record.id}>
                    <ModelCallRow
                      record={record}
                      trace={
                        record.retrieval_trace_id
                          ? tracesById.get(record.retrieval_trace_id) ?? null
                          : null
                      }
                    />
                  </li>
                ))}
              </ul>
            </div>

            <div className="space-y-2">
              <p className="text-sm font-medium text-stone-900">
                Retrieval traces ·{" "}
                <span className="font-mono text-xs font-normal tabular-nums text-stone-500">
                  {diagnosticsQuery.data.retrieval_traces.length}
                </span>
              </p>
              <ul className="divide-y divide-stone-100 rounded-lg border border-stone-200 bg-white">
                {diagnosticsQuery.data.retrieval_traces.map((trace) => (
                  <li key={trace.id}>
                    <RetrievalTraceRow trace={trace} />
                  </li>
                ))}
              </ul>
            </div>
          </>
        )}
      </div>
    </CollapsibleSection>
  );
}

const ROLE_LABELS: Record<string, string> = {
  incident_facts: "Incident facts",
  builder: "Builder",
  falsifier: "Falsifier",
  support_verifier: "Support verifier",
  ranker: "Ranker",
};

function roleLabel(role: string): string {
  return ROLE_LABELS[role] ?? role;
}

function usageSummary(usage: Record<string, unknown> | null): string | null {
  if (!usage) {
    return null;
  }
  const total = usage["total_tokens"];
  if (typeof total === "number") {
    return `${total} tokens`;
  }
  const keys = Object.keys(usage);
  return keys.length > 0 ? `${keys.length} usage field${keys.length === 1 ? "" : "s"}` : null;
}

function ModelCallRow({
  record,
  trace,
}: {
  record: ModelCallRecord;
  trace: RetrievalTrace | null;
}) {
  const usage = usageSummary(record.usage);
  return (
    <div className="px-4 py-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-sm font-medium text-stone-900">{roleLabel(record.role)}</span>
        <span className="meta">{record.substep}</span>
        <span className="meta">{record.model_identity}</span>
        {usage ? (
          <span className="meta ml-auto text-stone-600">{usage}</span>
        ) : (
          <span
            className="ml-auto cursor-help text-xs text-stone-500"
            title="A deterministic role makes no model call, so it reports no token usage."
          >
            No model call
          </span>
        )}
      </div>
      <div className="meta mt-1 flex flex-wrap gap-x-4 gap-y-1">
        <span>prompt {record.prompt_version}</span>
        <span>schema {record.schema_version}</span>
        {record.input_hash && (
          <span title={`prompt hash ${record.input_hash}`}>
            in#{record.input_hash.slice(0, 8)}
          </span>
        )}
        {record.output_hash && (
          <span title={`response hash ${record.output_hash}`}>
            out#{record.output_hash.slice(0, 8)}
          </span>
        )}
        {trace && (
          <span title="Linked retrieval trace for this call">
            retrieved {trace.cited_count} / {trace.chunk_count} chunks cited
          </span>
        )}
      </div>
      {record.structured_output && (
        <details className="mt-2">
          <summary className="cursor-pointer text-xs text-stone-500 transition-colors hover:text-stone-900">
            Structured outcome
          </summary>
          <pre className="mt-2 max-h-48 overflow-auto rounded-md border border-stone-200 bg-stone-50 p-3 font-mono text-xs leading-5 text-stone-600">
            {JSON.stringify(record.structured_output, null, 2)}
          </pre>
        </details>
      )}
    </div>
  );
}

function RetrievalTraceRow({ trace }: { trace: RetrievalTrace }) {
  const uncited = trace.chunk_count - trace.cited_count;
  return (
    <div className="px-4 py-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-sm font-medium text-stone-900">{roleLabel(trace.role)}</span>
        <span className="meta">{trace.substep}</span>
        <span className="meta">strategy {trace.strategy_version}</span>
        <span className="meta ml-auto text-stone-600">
          {trace.cited_count} / {trace.chunk_count} cited
        </span>
        {uncited > 0 && (
          <span
            className="meta cursor-help text-amber-700"
            title="These chunks were retrieved and shown to the role, but nothing cited them. This is a model omission, not evidence that was never retrieved."
          >
            {uncited} retrieved · uncited
          </span>
        )}
      </div>
      <p className="mt-1 text-xs text-stone-600">{trace.query}</p>
      {trace.chunks.length > 0 && (
        <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
          {trace.chunks.map((chunk) => (
            <li
              key={chunk.chunk_id}
              className={`inline-flex items-center gap-1 font-mono text-xs tabular-nums ${
                chunk.cited ? "text-stone-900" : "text-stone-400"
              }`}
              title={
                chunk.cited
                  ? "Cited by this role"
                  : "Retrieved but not cited by this role"
              }
            >
              <span
                className={`badge-dot ${chunk.cited ? "bg-ink-600" : "bg-stone-300"}`}
                aria-hidden="true"
              />
              #{chunk.sequence} L{chunk.line_start}-{chunk.line_end}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function downloadMarkdown(filename: string, markdown: string) {
  const blob = new Blob([markdown], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

function RunHypotheses({
  incidentId,
  runId,
  onFocusEvidence,
}: {
  incidentId: string;
  runId: string;
  onFocusEvidence: (ref: EvidenceRef) => void;
}) {
  const queryClient = useQueryClient();
  const [reviewError, setReviewError] = useState<string | null>(null);
  const hypothesesKey = ["run-hypotheses", incidentId, runId];
  const hypothesesQuery = useQuery<Hypothesis[]>({
    queryKey: hypothesesKey,
    queryFn: () => api.listRunHypotheses(incidentId, runId),
  });

  const reviewMutation = useMutation({
    mutationFn: ({
      hypothesisId,
      decision,
    }: {
      hypothesisId: string;
      decision: HypothesisReviewStatus;
    }) => api.reviewHypothesis(incidentId, runId, hypothesisId, decision),
    onMutate: () => {
      setReviewError(null);
    },
    onSuccess: (updated) => {
      queryClient.setQueryData<Hypothesis[]>(hypothesesKey, (current) =>
        current?.map((h) => (h.id === updated.id ? updated : h)),
      );
    },
    onError: (error) => {
      setReviewError(
        error instanceof Error ? error.message : "Hypothesis review could not be saved",
      );
    },
  });
  const noteMutation = useMutation({
    mutationFn: ({
      hypothesisId,
      body,
    }: {
      hypothesisId: string;
      body: string;
    }) => api.addReviewerNote(incidentId, runId, { hypothesis_id: hypothesisId, body }),
    onMutate: () => {
      setReviewError(null);
    },
    onSuccess: (note) => {
      queryClient.setQueryData<Hypothesis[]>(hypothesesKey, (current) =>
        current?.map((h) =>
          h.id === note.hypothesis_id
            ? { ...h, reviewer_notes: [...h.reviewer_notes, note] }
            : h,
        ),
      );
    },
    onError: (error) => {
      setReviewError(
        error instanceof Error ? error.message : "Reviewer note could not be saved",
      );
    },
  });

  if (hypothesesQuery.isPending) {
    return (
      <div className="flex items-center gap-2 border-t border-stone-200 px-5 py-3 text-xs text-stone-500">
        <Spinner /> Loading hypotheses…
      </div>
    );
  }

  if (hypothesesQuery.isError) {
    return (
      <div className="border-t border-stone-200 px-5 py-3 text-xs text-red-700">
        Hypotheses could not be loaded
      </div>
    );
  }

  const hypotheses = hypothesesQuery.data ?? [];
  if (hypotheses.length === 0) {
    return (
      <div className="border-t border-stone-200 px-5 py-3 text-xs text-stone-500">
        No RCA hypotheses: the configured model returned none for this evidence.
      </div>
    );
  }

  // Keep unsupported hypotheses visible among the review findings.
  const authoritative = hypotheses.filter((h) => h.support_status !== "unsupported");
  const findings = hypotheses.filter((h) => h.support_status === "unsupported");

  const renderHypothesis = (hypothesis: Hypothesis) => (
    <li key={hypothesis.id}>
      <HypothesisCard
        hypothesis={hypothesis}
        onReview={(decision) =>
          reviewMutation.mutate({ hypothesisId: hypothesis.id, decision })
        }
        isReviewing={
          reviewMutation.isPending &&
          reviewMutation.variables?.hypothesisId === hypothesis.id
        }
        onAddNote={(body) =>
          noteMutation.mutateAsync({ hypothesisId: hypothesis.id, body }).then(() => undefined)
        }
        isSavingNote={
          noteMutation.isPending &&
          noteMutation.variables?.hypothesisId === hypothesis.id
        }
        onFocusEvidence={onFocusEvidence}
      />
    </li>
  );

  return (
    <CollapsibleSection title={`Hypotheses · ${hypotheses.length}`}>
      {reviewError && (
        <p className="mx-5 mt-3 flex items-center gap-2 text-xs text-red-700">
          <Icon name="alert-circle" size={14} className="text-red-600" />
          {reviewError}
        </p>
      )}
      {authoritative.length > 0 && (
        <>
          <p className="px-5 pt-2 text-xs font-medium text-stone-500">
            RCA hypotheses · <span className="font-mono tabular-nums">{authoritative.length}</span>
          </p>
          <ol className="space-y-3 p-5 pt-3">{authoritative.map(renderHypothesis)}</ol>
        </>
      )}
      {findings.length > 0 && (
        <div className="border-t border-stone-200 bg-stone-50">
          <p className="flex items-center gap-2 px-5 pt-4 text-xs font-medium text-red-700">
            <span className="badge-dot bg-red-500" aria-hidden="true" />
            <span>
              Review findings · unsupported ·{" "}
              <span className="font-mono tabular-nums">{findings.length}</span>
            </span>
          </p>
          <p className="max-w-3xl px-5 pt-1 text-xs leading-relaxed text-stone-500">
            The cited evidence does not support these claims. They stay visible for the audit,
            but they are not part of the authoritative postmortem narrative.
          </p>
          <ol className="space-y-3 p-5 pt-3">{findings.map(renderHypothesis)}</ol>
        </div>
      )}
    </CollapsibleSection>
  );
}

function HypothesisCard({
  hypothesis,
  onReview,
  isReviewing,
  onAddNote,
  isSavingNote,
  onFocusEvidence,
}: {
  hypothesis: Hypothesis;
  onReview: (decision: HypothesisReviewStatus) => void;
  isReviewing: boolean;
  onAddNote: (body: string) => Promise<void>;
  isSavingNote: boolean;
  onFocusEvidence: (ref: EvidenceRef) => void;
}) {
  const [noteBody, setNoteBody] = useState("");

  async function submitNote() {
    const body = noteBody.trim();
    if (isSavingNote || !body) {
      return;
    }
    try {
      await onAddNote(body);
      setNoteBody("");
    } catch {
      // Failure is surfaced by noteMutation.onError via reviewError.
    }
  }

  return (
    <div className="rounded-lg border border-stone-200 bg-white">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-stone-100 px-4 py-4">
        <div className="flex min-w-0 flex-1 items-start gap-3">
          <Tip text={GLOSSARY.advisoryRank} className="shrink-0">
            <span className="w-6 cursor-help pt-px text-right font-mono text-sm tabular-nums text-stone-400">
              {hypothesis.advisory_rank ?? hypothesis.rank}
            </span>
          </Tip>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h4 className="text-sm font-medium leading-6 text-stone-900">{hypothesis.title}</h4>
              {hypothesis.leading_but_critically_challenged && (
                <Tip text={GLOSSARY.leadingChallenged}>
                  <span className="badge cursor-help bg-red-50 text-red-700 ring-red-200">
                    Leading, but challenged
                  </span>
                </Tip>
              )}
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
              <ClaimSupportBadge status={hypothesis.support_status} />
              <ReviewStatusBadge status={hypothesis.review_status} />
              {hypothesis.challenge && (
                <ChallengeSeverityBadge severity={hypothesis.challenge.severity} />
              )}
              {hypothesis.origin === "proposed" && (
                <Tip text={GLOSSARY.proposedAlternative}>
                  <span className="cursor-help text-stone-500">added by falsifier</span>
                </Tip>
              )}
              {hypothesis.assumption && (
                <Tip text={GLOSSARY.assumption}>
                  <span className="cursor-help text-amber-700">Assumption</span>
                </Tip>
              )}
            </div>
            <p className="mt-2 max-w-3xl text-sm leading-relaxed text-stone-700">
              {hypothesis.summary}
            </p>
            <SupportRationale
              status={hypothesis.support_status}
              rationale={hypothesis.support_rationale}
            />
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            onClick={() => onReview("accepted")}
            disabled={isReviewing || hypothesis.review_status === "accepted"}
            className="button-secondary"
          >
            Accept
          </button>
          <button
            type="button"
            onClick={() => onReview("rejected")}
            disabled={isReviewing || hypothesis.review_status === "rejected"}
            className="button-secondary"
          >
            Reject
          </button>
        </div>
      </div>

      <div className="px-4 py-3">
        <CollapsibleSection variant="inline" title="Details">
          <div className="space-y-5 pb-2">
            {hypothesis.supporting_evidence.length > 0 && (
              <EvidenceGroup
                label="Supporting evidence"
                refs={hypothesis.supporting_evidence}
                onFocusEvidence={onFocusEvidence}
              />
            )}
            {hypothesis.contradicting_evidence.length > 0 && (
              <EvidenceGroup
                label="Contradicting evidence"
                refs={hypothesis.contradicting_evidence}
                onFocusEvidence={onFocusEvidence}
              />
            )}

            {hypothesis.challenge && (
              <ChallengePanel challenge={hypothesis.challenge} onFocusEvidence={onFocusEvidence} />
            )}

            {hypothesis.ranking_rationale && (
              <RankingRationalePanel
                rationale={hypothesis.ranking_rationale}
                advisoryRank={hypothesis.advisory_rank}
                builderRank={hypothesis.rank}
              />
            )}

            {hypothesis.action_items.length > 0 && (
              <div className="space-y-2">
                <div className="flex items-center gap-2">
                  <p className="label">Suggested fixes</p>
                  <InfoTip text={GLOSSARY.remediation} />
                </div>
                <ul className="space-y-3">
                  {hypothesis.action_items.map((item) => (
                    <li key={item.id} className="text-sm text-stone-700">
                      <span className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                        <span>{item.description}</span>
                        <RemediationStatusBadge status={item.review_status} />
                      </span>
                      {item.link && (
                        <p className="mt-1 flex items-center gap-1 text-xs text-stone-500">
                          <Icon name="corner-down-right" size={14} />
                          {item.link.label}
                        </p>
                      )}
                      {item.evidence_refs.length > 0 && (
                        <EvidenceRefList
                          refs={item.evidence_refs}
                          onFocusEvidence={onFocusEvidence}
                        />
                      )}
                    </li>
                  ))}
                </ul>
                <p className="text-xs text-stone-500">
                  Decide each proposal in the Remediation review panel below.
                </p>
              </div>
            )}

            {hypothesis.unknowns.length > 0 && (
              <BulletGroup label="Open questions" tip={GLOSSARY.unknowns} items={hypothesis.unknowns} />
            )}
            {hypothesis.validation_steps.length > 0 && (
              <BulletGroup
                label="How to confirm it"
                tip={GLOSSARY.validationSteps}
                items={hypothesis.validation_steps}
              />
            )}

            <div className="space-y-2 border-t border-stone-100 pt-4">
              <p className="label">Reviewer notes</p>
              {hypothesis.reviewer_notes.length > 0 && (
                <ul className="space-y-2">
                  {hypothesis.reviewer_notes.map((note) => (
                    <li
                      key={note.id}
                      className="rounded-md border border-stone-200 bg-stone-50 px-3 py-2"
                    >
                      <p className="whitespace-pre-wrap text-sm leading-relaxed text-stone-700">
                        {note.body}
                      </p>
                      <p className="meta mt-1 text-stone-400">
                        <time dateTime={note.created_at}>{formatTimestamp(note.created_at)}</time>
                      </p>
                    </li>
                  ))}
                </ul>
              )}
              <form
                className="space-y-2"
                onSubmit={(event) => {
                  event.preventDefault();
                  void submitNote();
                }}
              >
                <textarea
                  value={noteBody}
                  onChange={(event) => setNoteBody(event.target.value)}
                  rows={3}
                  placeholder="Add reviewer context"
                  className="text-sm leading-relaxed"
                />
                <button
                  type="submit"
                  disabled={isSavingNote || !noteBody.trim()}
                  className="button-secondary"
                >
                  {isSavingNote ? "Saving…" : "Add note"}
                </button>
              </form>
            </div>
          </div>
        </CollapsibleSection>
      </div>
    </div>
  );
}

const CAUSAL_ROLE_OPTIONS: Array<{ value: CausalRole | "none"; label: string }> = [
  { value: "none", label: "Not a cause" },
  { value: "failure_mechanism", label: "Failure mechanism" },
  { value: "trigger", label: "Trigger" },
  { value: "amplifying_condition", label: "Amplifying condition" },
];

function hypothesisIsFinalizable(hypothesis: Hypothesis): boolean {
  return (
    hypothesis.review_status === "accepted" &&
    (hypothesis.support_status === "supported" ||
      hypothesis.support_status === "partial") &&
    hypothesis.supporting_evidence.some((ref) => ref.verifier_status === "verified")
  );
}

function RunConclusion({
  incidentId,
  runId,
  onFocusEvidence,
}: {
  incidentId: string;
  runId: string;
  onFocusEvidence: (ref: EvidenceRef) => void;
}) {
  const queryClient = useQueryClient();
  const conclusionQuery = useQuery<RootCauseConclusion | null>({
    queryKey: ["run-conclusion", incidentId, runId],
    // A 404 means this run is awaiting its first conclusion.
    queryFn: async () => {
      try {
        return await api.getRunConclusion(incidentId, runId);
      } catch (err) {
        if (err instanceof ApiError && err.status === 404) {
          return null;
        }
        throw err;
      }
    },
  });
  const hypothesesQuery = useQuery<Hypothesis[]>({
    queryKey: ["run-hypotheses", incidentId, runId],
    queryFn: () => api.listRunHypotheses(incidentId, runId),
  });
  const disputedQuery = useQuery<RootCauseConclusion[]>({
    queryKey: ["incident-disputed-conclusions", incidentId],
    queryFn: () => api.listIncidentDisputedConclusions(incidentId),
  });

  if (conclusionQuery.isPending) {
    return (
      <div className="flex items-center gap-2 border-t border-stone-200 px-5 py-3 text-xs text-stone-500">
        <Spinner /> Loading root cause conclusion…
      </div>
    );
  }

  if (conclusionQuery.isError) {
    return (
      <div className="border-t border-stone-200 px-5 py-3 text-xs text-red-700">
        Root cause conclusion could not be loaded
      </div>
    );
  }

  const conclusion = conclusionQuery.data ?? null;
  if (conclusion) {
    return (
      <ConclusionPanel
        incidentId={incidentId}
        runId={runId}
        conclusion={conclusion}
        hypotheses={hypothesesQuery.data ?? []}
        onFocusEvidence={onFocusEvidence}
        onDisputed={() => {
          void queryClient.invalidateQueries({
            queryKey: ["run-conclusion", incidentId, runId],
          });
          void queryClient.invalidateQueries({
            queryKey: ["run-postmortem", incidentId, runId],
          });
          void queryClient.invalidateQueries({
            queryKey: ["run-hypotheses", incidentId, runId],
          });
          void queryClient.invalidateQueries({
            queryKey: ["run-remediation", incidentId, runId],
          });
          void queryClient.invalidateQueries({
            queryKey: ["incident-disputed-conclusions", incidentId],
          });
        }}
        onSuperseded={(created) => {
          queryClient.setQueryData(["run-conclusion", incidentId, runId], created);
          queryClient.setQueryData<Postmortem>(
            ["run-postmortem", incidentId, runId],
            (current) =>
              current ? { ...current, conclusion_status: "finalized", conclusion: created } : current,
          );
          void queryClient.invalidateQueries({
            queryKey: ["run-postmortem", incidentId, runId],
          });
          void queryClient.invalidateQueries({
            queryKey: ["run-hypotheses", incidentId, runId],
          });
          void queryClient.invalidateQueries({
            queryKey: ["run-remediation", incidentId, runId],
          });
          void queryClient.invalidateQueries({
            queryKey: ["incident-disputed-conclusions", incidentId],
          });
        }}
      />
    );
  }

  return (
    <ConclusionForm
      incidentId={incidentId}
      runId={runId}
      hypotheses={hypothesesQuery.data ?? []}
      supersedeCandidates={(disputedQuery.data ?? []).filter((c) => c.run_id !== runId)}
      onFinalized={(created) => {
        queryClient.setQueryData(["run-conclusion", incidentId, runId], created);
        queryClient.setQueryData<Postmortem>(
          ["run-postmortem", incidentId, runId],
          (current) =>
            current ? { ...current, conclusion_status: "finalized", conclusion: created } : current,
        );
        void queryClient.invalidateQueries({ queryKey: ["run-postmortem", incidentId, runId] });
        void queryClient.invalidateQueries({ queryKey: ["run-remediation", incidentId, runId] });
        // A cross-run decision also changes the predecessor’s review status.
        void queryClient.invalidateQueries({
          queryKey: ["incident-disputed-conclusions", incidentId],
        });
        void queryClient.invalidateQueries({ queryKey: ["run-conclusion", incidentId] });
        void queryClient.invalidateQueries({ queryKey: ["run-postmortem", incidentId] });
      }}
    />
  );
}

type RemediationLinkOption = {
  value: string;
  label: string;
  payload: RemediationLinkInput;
};

function RunRemediation({
  incidentId,
  runId,
  onFocusEvidence,
}: {
  incidentId: string;
  runId: string;
  onFocusEvidence: (ref: EvidenceRef) => void;
}) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const remediationKey = ["run-remediation", incidentId, runId];
  const proposalsQuery = useQuery<ActionItem[]>({
    queryKey: remediationKey,
    queryFn: () => api.listRunRemediation(incidentId, runId),
  });
  // A run without a conclusion can still link remediation to an evidence gap.
  const conclusionQuery = useQuery<RootCauseConclusion | null>({
    queryKey: ["run-conclusion", incidentId, runId],
    queryFn: async () => {
      try {
        return await api.getRunConclusion(incidentId, runId);
      } catch {
        return null;
      }
    },
  });
  const hypothesesQuery = useQuery<Hypothesis[]>({
    queryKey: ["run-hypotheses", incidentId, runId],
    queryFn: () => api.listRunHypotheses(incidentId, runId),
  });

  const decideMutation = useMutation({
    mutationFn: ({
      actionItemId,
      payload,
    }: {
      actionItemId: string;
      payload: RemediationDecisionInput;
    }) => api.decideRunRemediation(incidentId, runId, actionItemId, payload),
    onMutate: () => setError(null),
    onSuccess: (updated) => {
      queryClient.setQueryData<ActionItem[]>(remediationKey, (current) =>
        current?.map((p) => (p.id === updated.id ? updated : p)),
      );
      void queryClient.invalidateQueries({ queryKey: ["run-hypotheses", incidentId, runId] });
      void queryClient.invalidateQueries({ queryKey: ["run-postmortem", incidentId, runId] });
    },
    onError: (err) =>
      setError(err instanceof Error ? err.message : "The decision could not be recorded"),
  });

  const linkOptions = useMemo<RemediationLinkOption[]>(() => {
    const options: RemediationLinkOption[] = [];
    const conclusion = conclusionQuery.data ?? null;
    if (conclusion) {
      const factors = [
        conclusion.failure_mechanism,
        ...conclusion.triggers,
        ...conclusion.amplifying_conditions,
      ];
      for (const factor of factors) {
        options.push({
          value: `cf:${factor.id}`,
          label: `Causal factor · ${factor.role.replace(/_/g, " ")}: ${factor.title}`,
          payload: { kind: "causal_factor", causal_factor_id: factor.id },
        });
      }
    }
    for (const hypothesis of hypothesesQuery.data ?? []) {
      const challenge = hypothesis.challenge;
      if (!challenge) {
        continue;
      }
      challenge.evidence_gaps.forEach((gap, index) => {
        options.push({
          value: `eg:${challenge.id}:${index}`,
          label: `Evidence gap · ${gap}`,
          payload: {
            kind: "evidence_gap",
            evidence_gap_challenge_id: challenge.id,
            evidence_gap_index: index,
          },
        });
      });
    }
    return options;
  }, [conclusionQuery.data, hypothesesQuery.data]);

  if (proposalsQuery.isPending) {
    return (
      <div className="flex items-center gap-2 border-t border-stone-200 px-5 py-3 text-xs text-stone-500">
        <Spinner /> Loading remediation proposals…
      </div>
    );
  }

  const proposals = proposalsQuery.data ?? [];

  return (
    <CollapsibleSection title={`Remediation review · ${proposals.length}`}>
      <p className="max-w-3xl px-5 pt-1 text-xs leading-relaxed text-stone-500">
        Generated remediation is a proposal, not committed work. Accept, reject or defer each
        one. To accept a proposal, link it to a finalized causal factor or a documented evidence
        gap.
      </p>
      {error && (
        <p className="mx-5 mt-3 flex items-center gap-2 text-xs text-red-700">
          <Icon name="alert-circle" size={14} className="text-red-600" />
          {error}
        </p>
      )}
      {proposals.length === 0 ? (
        <p className="px-5 py-3 text-xs text-stone-500">
          No remediation was generated for this run.
        </p>
      ) : (
        <ul className="space-y-3 p-5 pt-3">
          {proposals.map((proposal) => (
            <li key={proposal.id}>
              <RemediationProposalRow
                proposal={proposal}
                linkOptions={linkOptions}
                isDeciding={
                  decideMutation.isPending &&
                  decideMutation.variables?.actionItemId === proposal.id
                }
                onDecide={(payload) =>
                  decideMutation.mutate({ actionItemId: proposal.id, payload })
                }
                onFocusEvidence={onFocusEvidence}
              />
            </li>
          ))}
        </ul>
      )}
    </CollapsibleSection>
  );
}

function RemediationProposalRow({
  proposal,
  linkOptions,
  isDeciding,
  onDecide,
  onFocusEvidence,
}: {
  proposal: ActionItem;
  linkOptions: RemediationLinkOption[];
  isDeciding: boolean;
  onDecide: (payload: RemediationDecisionInput) => void;
  onFocusEvidence: (ref: EvidenceRef) => void;
}) {
  const [linkValue, setLinkValue] = useState("");
  const [rationale, setRationale] = useState(proposal.decision_rationale ?? "");
  const validLinkValue = linkOptions.some((option) => option.value === linkValue) ? linkValue : "";

  function accept() {
    const option = linkOptions.find((o) => o.value === validLinkValue);
    if (!option) {
      return;
    }
    onDecide({
      decision: "accepted",
      link: option.payload,
      rationale: rationale.trim() || undefined,
    });
  }

  function decideWithout(decision: RemediationStatus) {
    onDecide({ decision, rationale: rationale.trim() || undefined });
  }

  return (
    <div className="rounded-lg border border-stone-200 bg-white px-4 py-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <span className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <span className="text-sm font-medium text-stone-900">{proposal.description}</span>
            <RemediationStatusBadge status={proposal.review_status} />
          </span>
          {proposal.link && (
            <p className="mt-1 flex items-center gap-1 text-xs text-stone-500">
              <Icon name="corner-down-right" size={14} />
              {proposal.link.label}
            </p>
          )}
          {proposal.decided_by && (
            <p className="mt-1 text-xs text-stone-500">
              Decided by {proposal.decided_by_display || proposal.decided_by}
              {proposal.decided_at ? (
                <span className="font-mono tabular-nums">
                  {` on ${formatTimestamp(proposal.decided_at)}`}
                </span>
              ) : (
                ""
              )}
            </p>
          )}
          {proposal.evidence_refs.length > 0 && (
            <EvidenceRefList refs={proposal.evidence_refs} onFocusEvidence={onFocusEvidence} />
          )}
        </div>
      </div>

      <div className="mt-4 space-y-2 border-t border-stone-100 pt-4">
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={`Accept link target for ${proposal.description}`}
            value={validLinkValue}
            onChange={(event) => setLinkValue(event.target.value)}
            className="h-9 min-w-0 flex-1 py-0"
          >
            <option value="">Link to a causal factor or evidence gap…</option>
            {linkOptions.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={accept}
            disabled={isDeciding || !validLinkValue}
            className="button-secondary"
            title={
              linkOptions.length === 0
                ? "Finalize a conclusion or note an evidence gap first to link an accepted proposal."
                : undefined
            }
          >
            Accept proposal
          </button>
          <button
            type="button"
            onClick={() => decideWithout("rejected")}
            disabled={isDeciding || proposal.review_status === "rejected"}
            className="button-secondary"
          >
            Reject proposal
          </button>
          <button
            type="button"
            onClick={() => decideWithout("deferred")}
            disabled={isDeciding || proposal.review_status === "deferred"}
            className="button-secondary"
          >
            Defer proposal
          </button>
        </div>
        <input
          type="text"
          value={rationale}
          onChange={(event) => setRationale(event.target.value)}
          placeholder="Optional decision rationale"
        />
      </div>
    </div>
  );
}

function ConclusionPanel({
  incidentId,
  runId,
  conclusion,
  hypotheses,
  onFocusEvidence,
  onDisputed,
  onSuperseded,
}: {
  incidentId: string;
  runId: string;
  conclusion: RootCauseConclusion;
  hypotheses: Hypothesis[];
  onFocusEvidence: (ref: EvidenceRef) => void;
  onDisputed: () => void;
  onSuperseded: (conclusion: RootCauseConclusion) => void;
}) {
  const who = conclusion.finalized_by_display || conclusion.finalized_by;
  // A resolved dispute can still belong to a superseded conclusion.
  const superseded = conclusion.superseded_by !== null;
  const disputed = conclusion.disputed && !superseded;
  const stateRule = superseded
    ? "shadow-[inset_2px_0_0_#d6d3d1]"
    : disputed
      ? "shadow-[inset_2px_0_0_#dc2626]"
      : "shadow-[inset_2px_0_0_#059669]";
  return (
    <div className={`border-t border-stone-200 ${stateRule}`}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 pt-4">
        <p className="text-sm font-medium text-stone-900">Root cause conclusion</p>
        {superseded ? (
          <StateText tone="neutral">superseded</StateText>
        ) : disputed ? (
          <StateText tone="danger">disputed</StateText>
        ) : (
          <StateText tone="success">finalized by human</StateText>
        )}
        {conclusion.supersedes !== null && !superseded && (
          <span className="badge bg-ink-50 text-ink-700 ring-ink-200">
            superseding conclusion
          </span>
        )}
      </div>
      <p className="max-w-3xl px-5 pt-1 text-xs leading-relaxed text-stone-500">
        The human reviewer&apos;s decision. It is separate from the advisory ranking above,
        which only recommends plausible candidates. Finalized by {who} on{" "}
        <time dateTime={conclusion.finalized_at} className="font-mono tabular-nums">
          {formatTimestamp(conclusion.finalized_at)}
        </time>
        .
      </p>

      {disputed && (
        <div className="mx-5 mt-4 flex items-start gap-3 border-l-2 border-red-500 py-1 pl-4">
          <Icon name="alert-triangle" className="mt-0.5 text-red-600" />
          <div>
            <h4 className="text-sm font-medium text-stone-900">
              Disputed — returned to unresolved review
            </h4>
            <p className="mt-1 max-w-3xl text-xs leading-relaxed text-stone-600">
              A reviewer raised an open discrepancy against this conclusion. It is kept below
              for the audit, but it is no longer authoritative. The conclusion itself is never
              edited. Each disagreement is recorded as an append-only discrepancy.
            </p>
          </div>
        </div>
      )}

      {superseded && conclusion.superseded_by && (
        <div className="mx-5 mt-4 flex items-start gap-3 border-l-2 border-ink-300 py-1 pl-4">
          <svg
            className="mt-0.5 shrink-0 text-stone-500"
            width="16" height="16" viewBox="0 0 24 24" fill="none"
            stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8" />
            <path d="M21 3v5h-5" />
          </svg>
          <div>
            <h4 className="text-sm font-medium text-stone-900">
              Superseded: replaced by a newer conclusion
            </h4>
            <p className="mt-1 max-w-3xl text-xs leading-relaxed text-stone-600">
              A reviewer resolved the dispute by finalizing a superseding conclusion.
              This conclusion is kept for the audit, but it is no longer authoritative.{" "}
              {conclusion.superseded_by.disputed ? (
                // Only an undisputed successor at the end of the chain is authoritative.
                <>
                  The replacement conclusion is itself disputed, so the incident has no
                  authoritative conclusion and is under unresolved review.
                </>
              ) : (
                <>
                  The authoritative conclusion was finalized in analysis run{" "}
                  <code className="font-mono text-stone-800">
                    {conclusion.superseded_by.run_id}
                  </code>
                  .
                </>
              )}
            </p>
          </div>
        </div>
      )}

      <div className="space-y-5 p-5">
        <p className="max-w-3xl text-[15px] leading-relaxed text-stone-900">
          {conclusion.summary}
        </p>
        <CausalFactorGroup
          label="Failure mechanism"
          factors={[conclusion.failure_mechanism]}
          onFocusEvidence={onFocusEvidence}
        />
        {conclusion.triggers.length > 0 && (
          <CausalFactorGroup
            label="Triggers"
            factors={conclusion.triggers}
            onFocusEvidence={onFocusEvidence}
          />
        )}
        {conclusion.amplifying_conditions.length > 0 && (
          <CausalFactorGroup
            label="Amplifying conditions"
            factors={conclusion.amplifying_conditions}
            onFocusEvidence={onFocusEvidence}
          />
        )}

        {conclusion.human_assumptions.length > 0 && (
          <HumanAssumptionList assumptions={conclusion.human_assumptions} />
        )}

        {conclusion.discrepancies.length > 0 && (
          <div className="space-y-2 border-t border-stone-100 pt-4">
            <p className="flex items-center gap-2 text-xs font-medium text-red-700">
              <span className="badge-dot bg-red-500" aria-hidden="true" />
              <span>
                Discrepancies ·{" "}
                <span className="font-mono tabular-nums">{conclusion.discrepancies.length}</span>
              </span>
            </p>
            <ul className="space-y-3">
              {conclusion.discrepancies.map((discrepancy) => (
                <li key={discrepancy.id} className="border-l-2 border-red-200 pl-3">
                  <p className="whitespace-pre-wrap text-sm leading-relaxed text-stone-800">
                    {discrepancy.explanation}
                  </p>
                  <p className="mt-1 text-xs text-stone-500">
                    Raised by {discrepancy.raised_by_display || discrepancy.raised_by} on{" "}
                    <time dateTime={discrepancy.created_at} className="font-mono tabular-nums">
                      {formatTimestamp(discrepancy.created_at)}
                    </time>
                  </p>
                </li>
              ))}
            </ul>
          </div>
        )}

        {(conclusion.history.length > 0 || conclusion.superseded_by) && (
          <SupersedingChain
            history={conclusion.history}
            supersededBy={conclusion.superseded_by}
          />
        )}

        {!superseded && (
          <DiscrepancyForm
            incidentId={incidentId}
            runId={runId}
            disputed={disputed}
            onRaised={onDisputed}
          />
        )}
      </div>

      {disputed && (
        <ConclusionForm
          incidentId={incidentId}
          runId={runId}
          hypotheses={hypotheses}
          onFinalized={onSuperseded}
          supersede={{
            conclusionId: conclusion.id,
            // Default to the most recent unresolved discrepancy.
            discrepancyId:
              conclusion.discrepancies[conclusion.discrepancies.length - 1].id,
          }}
        />
      )}
    </div>
  );
}

function SupersedingChain({
  history,
  supersededBy,
}: {
  history: SupersededLink[];
  supersededBy: SupersededLink | null;
}) {
  const entries: Array<{ link: SupersededLink; label: string }> = [
    ...history.map((link) => ({ link, label: "Earlier conclusion" })),
    ...(supersededBy ? [{ link: supersededBy, label: "Superseded by" }] : []),
  ];
  return (
    <div className="space-y-2 border-t border-stone-100 pt-4">
      <p className="text-xs font-medium text-ink-700">
        Superseding chain ·{" "}
        <span className="font-mono tabular-nums">{entries.length}</span>
      </p>
      <ol className="space-y-3">
        {entries.map(({ link, label }) => (
          <li key={link.id} className="border-l-2 border-ink-200 pl-3">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="text-xs font-medium text-stone-900">{label}</span>
              {link.disputed && <StateText tone="danger">disputed</StateText>}
              <span className="meta text-stone-400">run {link.run_id}</span>
            </div>
            <p className="mt-1 whitespace-pre-wrap text-sm leading-relaxed text-stone-700">
              {link.summary}
            </p>
            <p className="mt-1 text-xs text-stone-500">
              Finalized by {link.finalized_by_display || link.finalized_by} on{" "}
              <time dateTime={link.finalized_at} className="font-mono tabular-nums">
                {formatTimestamp(link.finalized_at)}
              </time>
            </p>
          </li>
        ))}
      </ol>
    </div>
  );
}

function DiscrepancyForm({
  incidentId,
  runId,
  disputed,
  onRaised,
}: {
  incidentId: string;
  runId: string;
  disputed: boolean;
  onRaised: () => void;
}) {
  const [explanation, setExplanation] = useState("");
  const [error, setError] = useState<string | null>(null);

  const raiseMutation = useMutation({
    mutationFn: () =>
      api.raiseConclusionDiscrepancy(incidentId, runId, { explanation: explanation.trim() }),
    onMutate: () => setError(null),
    onSuccess: () => {
      setExplanation("");
      onRaised();
    },
    onError: (err) =>
      setError(err instanceof Error ? err.message : "Discrepancy could not be recorded"),
  });

  return (
    <form
      className="space-y-2 border-t border-stone-100 pt-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (explanation.trim()) {
          raiseMutation.mutate();
        }
      }}
    >
      <p className="text-sm font-medium text-stone-900">
        {disputed ? "Flag another discrepancy" : "Flag a discrepancy"}
      </p>
      <p className="max-w-3xl text-xs leading-relaxed text-stone-500">
        Recording a discrepancy disputes this conclusion and returns the incident to
        unresolved review. The conclusion itself is immutable and is preserved for audit.
      </p>
      <textarea
        value={explanation}
        onChange={(event) => setExplanation(event.target.value)}
        rows={3}
        placeholder="Explain what is wrong with this conclusion"
        className="text-sm leading-relaxed"
      />
      {error && (
        <p className="flex items-center gap-2 text-xs text-red-700">
          <Icon name="alert-circle" size={14} className="text-red-600" />
          {error}
        </p>
      )}
      <button
        type="submit"
        disabled={raiseMutation.isPending || !explanation.trim()}
        className="button-secondary"
      >
        {raiseMutation.isPending ? "Recording…" : "Flag discrepancy"}
      </button>
    </form>
  );
}

function CausalFactorGroup({
  label,
  factors,
  onFocusEvidence,
}: {
  label: string;
  factors: CausalFactor[];
  onFocusEvidence: (ref: EvidenceRef) => void;
}) {
  return (
    <div className="space-y-2">
      <p className="label">{label}</p>
      <ul className="space-y-2">
        {factors.map((factor) => (
          <li key={factor.id} className="rounded-lg border border-stone-200 bg-white px-4 py-3">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
              <span className="text-sm font-medium text-stone-900">{factor.title}</span>
              {factor.advisory_rank !== null && (
                <span className="meta">advisory rank {factor.advisory_rank}</span>
              )}
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
              <ClaimSupportBadge status={factor.support_status} />
              {factor.challenge?.severity === "critical" && (
                <StateText tone="danger">critically challenged</StateText>
              )}
            </div>
            <p className="mt-2 max-w-3xl text-sm leading-relaxed text-stone-700">
              {factor.summary}
            </p>
            {factor.partial_support_acknowledgment && (
              <div className="mt-3 border-l-2 border-amber-500 pl-3">
                <p className="text-xs font-medium text-amber-700">Partial support</p>
                <p className="mt-1 text-xs leading-relaxed text-stone-700">
                  {factor.partial_support_acknowledgment}
                </p>
              </div>
            )}
            {factor.challenge?.severity === "critical" && (
              <div className="mt-3">
                <ChallengePanel
                  challenge={factor.challenge}
                  onFocusEvidence={onFocusEvidence}
                />
              </div>
            )}
            {factor.critical_challenge_override && (
              <div className="mt-3 border-l-2 border-red-500 pl-3">
                <p className="text-xs font-medium text-red-700">
                  Critical challenge unresolved: included with an override, not definitive
                </p>
                <p className="mt-1 text-xs leading-relaxed text-stone-700">
                  {factor.critical_challenge_override}
                </p>
              </div>
            )}
            {factor.supporting_evidence.length > 0 && (
              <div className="mt-2">
                <EvidenceRefList
                  refs={factor.supporting_evidence}
                  onFocusEvidence={onFocusEvidence}
                />
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

function HumanAssumptionList({ assumptions }: { assumptions: HumanAssumption[] }) {
  return (
    <div className="space-y-2">
      <p className="flex items-center gap-3">
        <span className="label">Human assumptions</span>
        <StateText tone="warning">not evidence-backed</StateText>
      </p>
      <ul className="space-y-2 border-l-2 border-amber-500 pl-3">
        {assumptions.map((assumption) => (
          <li key={assumption.id} className="text-sm leading-relaxed text-stone-800">
            {assumption.statement}
          </li>
        ))}
      </ul>
    </div>
  );
}

function pruneByEligible<T>(
  current: Record<string, T>,
  byId: Map<string, Hypothesis>,
): Record<string, T> {
  const next: Record<string, T> = {};
  let changed = false;
  for (const [id, value] of Object.entries(current)) {
    if (byId.has(id)) {
      next[id] = value;
    } else {
      changed = true;
    }
  }
  return changed ? next : current;
}

function ConclusionForm({
  incidentId,
  runId,
  hypotheses,
  onFinalized,
  supersede,
  supersedeCandidates,
}: {
  incidentId: string;
  runId: string;
  hypotheses: Hypothesis[];
  onFinalized: (conclusion: RootCauseConclusion) => void;
  // Same-run supersession fixes the predecessor and discrepancy.
  supersede?: { conclusionId: string; discrepancyId: string };
  supersedeCandidates?: RootCauseConclusion[];
}) {
  const [roles, setRoles] = useState<Record<string, CausalRole | "none">>({});
  const [acknowledgments, setAcknowledgments] = useState<Record<string, string>>({});
  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const [summary, setSummary] = useState("");
  const [assumptionsText, setAssumptionsText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [selectedPredecessorId, setSelectedPredecessorId] = useState("");

  const candidates = supersede === undefined ? (supersedeCandidates ?? []) : [];
  const selectedCandidate = candidates.find((c) => c.id === selectedPredecessorId) ?? null;
  const effectiveSupersede =
    supersede ??
    (selectedCandidate
      ? {
          conclusionId: selectedCandidate.id,
          discrepancyId:
            selectedCandidate.discrepancies[selectedCandidate.discrepancies.length - 1]?.id ?? "",
        }
      : undefined);

  const eligible = useMemo(() => hypotheses.filter(hypothesisIsFinalizable), [hypotheses]);
  const byId = useMemo(() => new Map(eligible.map((h) => [h.id, h])), [eligible]);

  useEffect(() => {
    setRoles((current) => pruneByEligible(current, byId));
    setAcknowledgments((current) => pruneByEligible(current, byId));
    setOverrides((current) => pruneByEligible(current, byId));
  }, [byId]);

  // Mirror the API rules so the reviewer can qualify weak or critically challenged evidence.
  const needsAcknowledgment = (h: Hypothesis) => h.support_status === "partial";
  const needsOverride = (h: Hypothesis, role: CausalRole | "none") =>
    role === "failure_mechanism" && h.challenge?.severity === "critical";

  const factors: CausalFactorInput[] = Object.entries(roles)
    .filter(([hypothesis_id, role]) => byId.has(hypothesis_id) && role !== "none")
    .map(([hypothesis_id, role]) => {
      const hypothesis = byId.get(hypothesis_id)!;
      const input: CausalFactorInput = { hypothesis_id, role: role as CausalRole };
      if (needsAcknowledgment(hypothesis)) {
        input.partial_support_acknowledgment = (acknowledgments[hypothesis_id] ?? "").trim();
      }
      if (needsOverride(hypothesis, role)) {
        input.critical_challenge_override = (overrides[hypothesis_id] ?? "").trim();
      }
      return input;
    });
  const failureMechanismCount = factors.filter(
    (factor) => factor.role === "failure_mechanism",
  ).length;
  const humanAssumptions = assumptionsText
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
  const qualificationsComplete = factors.every((factor) => {
    const hypothesis = byId.get(factor.hypothesis_id);
    if (!hypothesis) return false;
    if (needsAcknowledgment(hypothesis) && !factor.partial_support_acknowledgment) {
      return false;
    }
    if (needsOverride(hypothesis, factor.role) && !factor.critical_challenge_override) {
      return false;
    }
    return true;
  });
  const isSupersede = effectiveSupersede !== undefined;
  const canFinalize =
    failureMechanismCount === 1 &&
    summary.trim().length > 0 &&
    qualificationsComplete &&
    (!isSupersede || (effectiveSupersede?.discrepancyId ?? "").length > 0);

  const finalizeMutation = useMutation({
    mutationFn: () => {
      const base = {
        summary: summary.trim(),
        factors,
        human_assumptions: humanAssumptions,
      };
      if (effectiveSupersede) {
        return api.supersedeRunConclusion(incidentId, runId, {
          ...base,
          supersedes_conclusion_id: effectiveSupersede.conclusionId,
          discrepancy_id: effectiveSupersede.discrepancyId,
        });
      }
      return api.finalizeRunConclusion(incidentId, runId, base);
    },
    onMutate: () => setError(null),
    onSuccess: (created) => onFinalized(created),
    onError: (err) =>
      setError(
        err instanceof Error
          ? err.message
          : isSupersede
            ? "Superseding conclusion could not be finalized"
            : "Conclusion could not be finalized",
      ),
  });

  return (
    <div
      className={
        isSupersede
          ? "border-t border-stone-200 shadow-[inset_2px_0_0_#2f4ea3]"
          : "border-t border-stone-200 bg-stone-50"
      }
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 pt-4">
        <p
          className={`text-sm font-medium ${isSupersede ? "text-ink-700" : "text-stone-900"}`}
        >
          {isSupersede ? "Supersede this conclusion" : "Root cause conclusion"}
        </p>
        {!isSupersede && <StateText tone="neutral">not finalized</StateText>}
      </div>
      <p className="max-w-3xl px-5 pt-1 text-xs leading-relaxed text-stone-500">
        {isSupersede
          ? "Resolve this dispute by finalizing a new conclusion from this run's accepted, evidence-backed hypotheses (reinterpretation of the same evidence). The disputed conclusion is preserved for audit; authority moves to the new one. For new evidence, start a new analysis run and supersede from there."
          : "Accepting a hypothesis keeps it as credible; it does not declare a root cause. Finalize a conclusion from the accepted, evidence-backed hypotheses below by assigning exactly one failure mechanism plus any triggers and amplifying conditions. A finalized conclusion is immutable."}
      </p>

      <form
        className="space-y-4 p-5"
        onSubmit={(event) => {
          event.preventDefault();
          if (canFinalize && !finalizeMutation.isPending) {
            finalizeMutation.mutate();
          }
        }}
      >
        {candidates.length > 0 && (
          <label className="block space-y-2">
            <span className="text-sm font-medium text-stone-700">Finalize as</span>
            <select
              value={selectedPredecessorId}
              onChange={(event) => setSelectedPredecessorId(event.target.value)}
              aria-label="Conclusion target"
            >
              <option value="">New root cause conclusion</option>
              {candidates.map((candidate) => (
                <option key={candidate.id} value={candidate.id}>
                  Supersede disputed conclusion (run {candidate.run_id.slice(0, 8)}):{" "}
                  {candidate.summary}
                </option>
              ))}
            </select>
            <p className="max-w-3xl text-xs leading-relaxed text-stone-500">
              This run can resolve a disputed conclusion from earlier in the incident by
              superseding it with this run&apos;s evidence, or finalize a fresh
              conclusion. Authority moves to the superseding conclusion; the disputed
              one is preserved for audit.
            </p>
          </label>
        )}
        {eligible.length === 0 ? (
          <p className="rounded-lg border border-dashed border-stone-300 bg-white px-4 py-3 text-xs text-stone-500">
            No hypothesis is ready to finalize yet. Accept a hypothesis that has
            supported or partial evidence with verified citations first.
          </p>
        ) : (
          <ul className="space-y-2">
            {eligible.map((hypothesis) => {
              const role = roles[hypothesis.id] ?? "none";
              const showAcknowledgment = role !== "none" && needsAcknowledgment(hypothesis);
              const showOverride = needsOverride(hypothesis, role);
              const isCritical = hypothesis.challenge?.severity === "critical";
              return (
                <li
                  key={hypothesis.id}
                  className="space-y-3 rounded-lg border border-stone-200 bg-white px-4 py-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="min-w-0">
                      <span className="block truncate text-sm font-medium text-stone-900">
                        {hypothesis.title}
                      </span>
                      <span className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
                        <ClaimSupportBadge status={hypothesis.support_status} />
                        {isCritical && (
                          <StateText tone="danger">critically challenged</StateText>
                        )}
                      </span>
                    </div>
                    <label className="flex items-center gap-2 text-xs text-stone-600">
                      <span>Role</span>
                      <select
                        className="h-8 w-auto py-0 pl-2 pr-8 text-xs"
                        value={role}
                        onChange={(event) =>
                          setRoles((current) => ({
                            ...current,
                            [hypothesis.id]: event.target.value as CausalRole | "none",
                          }))
                        }
                        aria-label={`Causal role for ${hypothesis.title}`}
                      >
                        {CAUSAL_ROLE_OPTIONS.map((option) => (
                          <option key={option.value} value={option.value}>
                            {option.label}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>

                  {showAcknowledgment && (
                    <label className="block space-y-1 border-l-2 border-amber-500 pl-3">
                      <span className="text-xs font-medium text-amber-700">
                        Partial-support acknowledgment (required)
                      </span>
                      <textarea
                        value={acknowledgments[hypothesis.id] ?? ""}
                        onChange={(event) =>
                          setAcknowledgments((current) => ({
                            ...current,
                            [hypothesis.id]: event.target.value,
                          }))
                        }
                        rows={2}
                        placeholder="Describe what the evidence supports and what remains uncertain"
                        aria-label={`Partial-support acknowledgment for ${hypothesis.title}`}
                        className="text-xs leading-relaxed"
                      />
                    </label>
                  )}

                  {showOverride && (
                    <label className="block space-y-1 border-l-2 border-red-500 pl-3">
                      <span className="text-xs font-medium text-red-700">
                        Critical-challenge override (required)
                      </span>
                      <p className="text-xs text-stone-500">
                        This hypothesis has an unresolved critical challenge. To use it as
                        the failure mechanism, address the challenge here. The challenge is
                        preserved and the conclusion stays non-definitive.
                      </p>
                      <textarea
                        value={overrides[hypothesis.id] ?? ""}
                        onChange={(event) =>
                          setOverrides((current) => ({
                            ...current,
                            [hypothesis.id]: event.target.value,
                          }))
                        }
                        rows={2}
                        placeholder="Explain why the critical challenge does not block this as the failure mechanism"
                        aria-label={`Critical-challenge override for ${hypothesis.title}`}
                        className="text-xs leading-relaxed"
                      />
                    </label>
                  )}
                </li>
              );
            })}
          </ul>
        )}

        <label className="block space-y-2">
          <span className="text-sm font-medium text-stone-700">Conclusion summary</span>
          <textarea
            value={summary}
            onChange={(event) => setSummary(event.target.value)}
            rows={3}
            placeholder="Summarize the causal account drawn from the factors above"
            className="text-sm leading-relaxed"
          />
        </label>

        <label className="block space-y-2">
          <span className="text-sm font-medium text-stone-700">
            Human assumptions <span className="font-normal text-stone-500">(optional)</span>
          </span>
          <p className="max-w-3xl text-xs leading-relaxed text-stone-500">
            Unevidenced beliefs, one per line. They are recorded separately and labeled as
            assumptions. They never render as evidence-backed causal factors.
          </p>
          <textarea
            value={assumptionsText}
            onChange={(event) => setAssumptionsText(event.target.value)}
            rows={2}
            placeholder="One assumption per line"
            aria-label="Human assumptions"
            className="text-sm leading-relaxed"
          />
        </label>

        {failureMechanismCount > 1 && (
          <p className="text-xs text-amber-700">
            Choose exactly one failure mechanism.
          </p>
        )}
        {failureMechanismCount === 1 && !qualificationsComplete && (
          <p className="text-xs text-amber-700">
            Add the required partial-support acknowledgment or critical-challenge
            override for the factors above before finalizing.
          </p>
        )}
        {error && (
          <p className="flex items-center gap-2 text-xs text-red-700">
            <Icon name="alert-circle" size={14} className="text-red-600" />
            {error}
          </p>
        )}

        <button
          type="submit"
          disabled={!canFinalize || finalizeMutation.isPending}
          className="button-primary"
        >
          {finalizeMutation.isPending
            ? isSupersede
              ? "Superseding…"
              : "Finalizing…"
            : isSupersede
              ? "Finalize superseding conclusion"
              : "Finalize root cause conclusion"}
        </button>
      </form>
    </div>
  );
}

function EvidenceGroup({
  label,
  refs,
  onFocusEvidence,
}: {
  label: string;
  refs: EvidenceRef[];
  onFocusEvidence: (ref: EvidenceRef) => void;
}) {
  return (
    <div className="space-y-1">
      <p className="label">{label}</p>
      <EvidenceRefList refs={refs} onFocusEvidence={onFocusEvidence} />
    </div>
  );
}

function EvidenceRefList({
  refs,
  onFocusEvidence,
}: {
  refs: EvidenceRef[];
  onFocusEvidence: (ref: EvidenceRef) => void;
}) {
  return (
    <ul className="mt-1 space-y-1">
      {refs.map((ref) => (
        <li key={ref.id}>
          <CitationButton evidenceRef={ref} onFocusEvidence={onFocusEvidence} />
        </li>
      ))}
    </ul>
  );
}

// One citation: status icon, the line address as a keycap, and the cited text.
function CitationButton({
  evidenceRef: ref,
  onFocusEvidence,
}: {
  evidenceRef: EvidenceRef;
  onFocusEvidence: (ref: EvidenceRef) => void;
}) {
  return (
    <button
      type="button"
      onClick={() => onFocusEvidence(ref)}
      className="-mx-2 flex w-[calc(100%+1rem)] items-start gap-2 rounded-md px-2 py-1 text-left text-xs leading-5 text-stone-600 transition-colors hover:bg-stone-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-ink-500/40"
    >
      <span className="flex h-5 shrink-0 items-center">
        <CitationStatusBadge status={ref.verifier_status} />
      </span>
      <span className="cite mt-px shrink-0 whitespace-nowrap">
        {ref.source_name}:{ref.line_start}
        {ref.line_end !== ref.line_start ? `-${ref.line_end}` : ""}
      </span>{" "}
      <CitationSnippet snippet={ref.snippet} />
    </button>
  );
}

function CitationSnippet({ snippet }: { snippet: string }) {
  return (
    <span className="min-w-0 whitespace-pre-wrap break-words font-mono leading-5 text-stone-600">
      {snippet}
    </span>
  );
}

const CITATION_STATUS_LABEL: Record<EvidenceRef["verifier_status"], string> = {
  verified: "Citation verified: resolves to its exact immutable artifact lines",
  unverified: "Citation not yet verified",
  artifact_missing: "Broken citation: the cited artifact is missing",
  line_range_invalid: "Broken citation: the cited line range does not exist",
  snippet_mismatch: "Broken citation: the snippet no longer matches the cited lines",
};

function CitationStatusBadge({
  status,
}: {
  status: EvidenceRef["verifier_status"];
}) {
  const label = CITATION_STATUS_LABEL[status];
  if (status === "verified") {
    return (
      <svg
        className="shrink-0 text-emerald-600"
        width="14"
        height="14"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        role="img"
        aria-label={label}
      >
        <title>{label}</title>
        <path d="M20 6 9 17l-5-5" />
      </svg>
    );
  }
  const tone =
    status === "unverified" ? "text-stone-400" : "text-red-600";
  return (
    <svg
      className={`shrink-0 ${tone}`}
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      role="img"
      aria-label={label}
    >
      <title>{label}</title>
      <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z" />
      <path d="M12 9v4" />
      <path d="M12 17h.01" />
    </svg>
  );
}

function BulletGroup({ label, items, tip }: { label: string; items: string[]; tip?: string }) {
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <p className="label">{label}</p>
        {tip && <InfoTip text={tip} />}
      </div>
      <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed text-stone-700 marker:text-stone-300">
        {items.map((item, index) => (
          <li key={index}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

const RANKING_DIMENSION_LABELS: Array<{ key: keyof RankingRationale; label: string }> = [
  { key: "support_strength", label: "Support strength" },
  { key: "counterevidence_severity", label: "Counterevidence severity" },
  { key: "explanatory_coverage", label: "Explanatory coverage" },
  { key: "evidence_gaps", label: "Evidence gaps" },
  { key: "assumption_dependence", label: "Assumption dependence" },
];

function RankingRationalePanel({
  rationale,
  advisoryRank,
  builderRank,
}: {
  rationale: RankingRationale;
  advisoryRank: number | null;
  builderRank: number;
}) {
  const reordered = advisoryRank !== null && advisoryRank !== builderRank;
  return (
    <div className="space-y-2 border-t border-stone-100 pt-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="flex items-center gap-2">
          <p className="label">How the agent ranked this</p>
          <InfoTip text={GLOSSARY.whyThisRank} />
        </span>
        {advisoryRank !== null && (
          <Tip text={GLOSSARY.advisoryRank}>
            <span className="meta cursor-help text-stone-600">plausibility #{advisoryRank}</span>
          </Tip>
        )}
        {reordered && (
          <Tip text={GLOSSARY.generatedOrder}>
            <span className="meta cursor-help underline decoration-stone-300 decoration-dotted underline-offset-2">
              re-ranked from #{builderRank}
            </span>
          </Tip>
        )}
      </div>
      <p className="max-w-3xl text-sm leading-relaxed text-stone-700">{rationale.summary}</p>
      <dl className="grid gap-x-6 gap-y-2 pt-1 sm:grid-cols-2">
        {RANKING_DIMENSION_LABELS.map(({ key, label }) => (
          <div key={key} className="text-xs">
            <dt className="text-stone-500">{label}</dt>
            <dd className="mt-0.5 text-stone-700">{rationale[key]}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function ChallengePanel({
  challenge,
  onFocusEvidence,
}: {
  challenge: HypothesisChallenge;
  onFocusEvidence: (ref: EvidenceRef) => void;
}) {
  const critical = challenge.severity === "critical";
  return (
    <div
      className={`space-y-4 border-l-2 py-1 pl-4 ${
        critical ? "border-red-500" : "border-stone-200"
      }`}
    >
      <div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="flex items-center gap-2">
            <p className="label">Stress test</p>
            <InfoTip text={GLOSSARY.falsification} />
          </span>
          <span className="text-xs">
            <ChallengeSeverityBadge severity={challenge.severity} />
          </span>
        </div>
        <p className="mt-1 max-w-3xl text-sm leading-relaxed text-stone-700">
          {challenge.challenged_claim}
        </p>
      </div>

      {challenge.counterclaims.length > 0 && (
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <p className="label">Points against it</p>
            <InfoTip text={GLOSSARY.counterclaims} />
          </div>
          <ul className="space-y-3">
            {challenge.counterclaims.map((counter) => (
              <li key={counter.id} className="text-sm text-stone-700">
                <span className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                  <span>{counter.statement}</span>
                  {counter.assumption && (
                    <span className="text-xs text-amber-700">Assumption</span>
                  )}
                </span>
                {counter.evidence_refs.length > 0 && (
                  <EvidenceRefList refs={counter.evidence_refs} onFocusEvidence={onFocusEvidence} />
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {challenge.evidence_gaps.length > 0 && (
        <BulletGroup label="What's missing" tip={GLOSSARY.evidenceGaps} items={challenge.evidence_gaps} />
      )}
      {challenge.falsification_tests.length > 0 && (
        <BulletGroup
          label="Ways to test this"
          tip={GLOSSARY.falsificationTests}
          items={challenge.falsification_tests}
        />
      )}
    </div>
  );
}

const CHALLENGE_SEVERITY_BADGE: Record<ChallengeSeverity, { label: string; tone: Tone }> = {
  critical: { label: "critical challenge", tone: "danger" },
  material: { label: "material challenge", tone: "warning" },
  minor: { label: "minor challenge", tone: "neutral" },
};

const CHALLENGE_SEVERITY_TIP: Record<ChallengeSeverity, string> = {
  critical: GLOSSARY.challengeCritical,
  material: GLOSSARY.challengeMaterial,
  minor: GLOSSARY.challengeMinor,
};

function ChallengeSeverityBadge({ severity }: { severity: ChallengeSeverity }) {
  const config = CHALLENGE_SEVERITY_BADGE[severity];
  return (
    <Tip text={CHALLENGE_SEVERITY_TIP[severity]}>
      <StateText tone={config.tone} className="cursor-help">
        {config.label}
      </StateText>
    </Tip>
  );
}

function ReviewStatusBadge({ status }: { status: HypothesisReviewStatus }) {
  const map: Record<HypothesisReviewStatus, { tone: Tone; label: string; tip: string }> = {
    proposed: {
      tone: "neutral",
      label: "needs your review",
      tip: GLOSSARY.reviewProposed,
    },
    accepted: {
      tone: "success",
      label: "accepted",
      tip: GLOSSARY.reviewAccepted,
    },
    rejected: {
      tone: "danger",
      label: "rejected",
      tip: GLOSSARY.reviewRejected,
    },
  };
  const cfg = map[status];
  return (
    <Tip text={cfg.tip}>
      <StateText tone={cfg.tone} className="cursor-help">
        {cfg.label}
      </StateText>
    </Tip>
  );
}

const REMEDIATION_STATUS_BADGE: Record<RemediationStatus, { label: string; tone: Tone }> = {
  proposed: { label: "proposed", tone: "neutral" },
  accepted: { label: "accepted", tone: "success" },
  rejected: { label: "rejected", tone: "danger" },
  deferred: { label: "deferred", tone: "warning" },
};

function RemediationStatusBadge({ status }: { status: RemediationStatus }) {
  const config = REMEDIATION_STATUS_BADGE[status];
  return (
    <StateText tone={config.tone} className="text-xs">
      {config.label}
    </StateText>
  );
}

const CLAIM_SUPPORT_BADGE: Record<
  ClaimSupportStatus,
  { label: string; tone: Tone } | null
> = {
  unevaluated: null,
  supported: { label: "supported", tone: "success" },
  partial: { label: "partial support", tone: "warning" },
  unsupported: { label: "unsupported", tone: "danger" },
};

const CLAIM_SUPPORT_TIP: Record<ClaimSupportStatus, string> = {
  unevaluated: "",
  supported: GLOSSARY.supported,
  partial: GLOSSARY.partial,
  unsupported: GLOSSARY.unsupported,
};

function ClaimSupportBadge({ status }: { status: ClaimSupportStatus }) {
  const config = CLAIM_SUPPORT_BADGE[status];
  if (!config) {
    return null;
  }
  return (
    <Tip text={CLAIM_SUPPORT_TIP[status]}>
      <StateText tone={config.tone} className="cursor-help">
        {config.label}
      </StateText>
    </Tip>
  );
}

function SupportRationale({
  status,
  rationale,
}: {
  status: ClaimSupportStatus;
  rationale: string | null;
}) {
  if (!rationale || status === "supported" || status === "unevaluated") {
    return null;
  }
  const rule = status === "unsupported" ? "border-red-500" : "border-amber-500";
  return (
    <p className={`mt-2 max-w-3xl border-l-2 pl-3 text-xs leading-relaxed text-stone-600 ${rule}`}>
      {rationale}
    </p>
  );
}

function RunTimeline({
  incidentId,
  runId,
  onFocusEvidence,
}: {
  incidentId: string;
  runId: string;
  onFocusEvidence: (ref: EvidenceRef) => void;
}) {
  const timelineQuery = useQuery<TimelineEvent[]>({
    queryKey: ["run-timeline", incidentId, runId],
    queryFn: () => api.listRunTimeline(incidentId, runId),
  });

  if (timelineQuery.isPending) {
    return (
      <div className="flex items-center gap-2 border-t border-stone-200 px-5 py-3 text-xs text-stone-500">
        <Spinner /> Loading timeline…
      </div>
    );
  }

  if (timelineQuery.isError) {
    return (
      <div className="border-t border-stone-200 px-5 py-3 text-xs text-red-700">
        Timeline candidates could not be loaded
      </div>
    );
  }

  const events = timelineQuery.data ?? [];
  if (events.length === 0) {
    return (
      <div className="border-t border-stone-200 px-5 py-3 text-xs text-stone-500">
        No timeline candidates: the included evidence had no recognizable timestamps.
      </div>
    );
  }

  return (
    <CollapsibleSection title={`Timeline candidates · ${events.length}`}>
      <ol className="divide-y divide-stone-100 px-5 pb-3">
        {events.map((event) => (
          <li key={event.id} className="flex items-start gap-4 py-3">
            <span className="w-44 shrink-0 pt-0.5">
              <span className="block font-mono text-xs leading-5 tabular-nums text-stone-600">
                {event.normalized_ts
                  ? new Date(event.normalized_ts).toISOString().replace(".000Z", "Z")
                  : event.original_ts_text ?? "no timestamp"}
              </span>
              {event.uncertain && (
                <span className="mt-1 flex items-center gap-2 text-xs text-amber-700">
                  <span className="badge-dot bg-amber-500" aria-hidden="true" />
                  inferred
                </span>
              )}
            </span>
            <div className="min-w-0 flex-1 space-y-1">
              <p className="text-sm leading-6 text-stone-900">{event.description}</p>
              {event.evidence_refs.map((ref) => (
                <CitationButton key={ref.id} evidenceRef={ref} onFocusEvidence={onFocusEvidence} />
              ))}
            </div>
          </li>
        ))}
      </ol>
    </CollapsibleSection>
  );
}

function RunImpact({
  incidentId,
  runId,
  onFocusEvidence,
}: {
  incidentId: string;
  runId: string;
  onFocusEvidence: (ref: EvidenceRef) => void;
}) {
  const impactQuery = useQuery<ImpactClaim[]>({
    queryKey: ["run-impact", incidentId, runId],
    queryFn: () => api.listRunImpactClaims(incidentId, runId),
  });

  if (impactQuery.isPending) {
    return (
      <div className="flex items-center gap-2 border-t border-stone-200 px-5 py-3 text-xs text-stone-500">
        <Spinner /> Loading impact…
      </div>
    );
  }

  if (impactQuery.isError) {
    return (
      <div className="border-t border-stone-200 px-5 py-3 text-xs text-red-700">
        Impact analysis could not be loaded
      </div>
    );
  }

  const claims = impactQuery.data ?? [];
  if (claims.length === 0) {
    return (
      <div className="border-t border-stone-200 px-5 py-3 text-xs text-stone-500">
        No impact recorded: the included evidence showed no observed incident impact.
      </div>
    );
  }

  return (
    <CollapsibleSection title={`Impact · ${claims.length}`}>
      <ul className="divide-y divide-stone-100 px-5 pb-3">
        {claims.map((claim) => (
          <li key={claim.id} className="py-3 text-sm text-stone-700">
            <p className="max-w-3xl leading-6 text-stone-900">{claim.description}</p>
            <span className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
              <ClaimSupportBadge status={claim.support_status} />
              {claim.assumption && <span className="text-amber-700">Assumption</span>}
            </span>
            <SupportRationale
              status={claim.support_status}
              rationale={claim.support_rationale}
            />
            {claim.evidence_refs.length > 0 && (
              <EvidenceRefList
                refs={claim.evidence_refs}
                onFocusEvidence={onFocusEvidence}
              />
            )}
          </li>
        ))}
      </ul>
    </CollapsibleSection>
  );
}

function failureCodeLabel(code: string): string {
  const map: Record<string, string> = {
    repair_exhausted: "Repair exhausted",
    budget_exhausted: "Reasoning budget exhausted",
    limit_exceeded: "Limit exceeded",
    server_restarted: "Interrupted by server restart",
  };
  return map[code] ?? code;
}

const STAGE_WARNING: Record<string, { label: string; tip: string }> = {
  uncited_claim: {
    label: "uncited claim",
    tip: "This stage produced a claim with no citation to your evidence. It stays visible but flagged, and it is not treated as established fact.",
  },
  unsupported_claim: {
    label: "unsupported claim",
    tip: "A claim's citation didn't actually back it up. It's kept for audit, not presented as an established finding.",
  },
  partial_claim_support: {
    label: "partial support",
    tip: "At least one claim is only partly backed by the evidence it cites. Read those with caution.",
  },
  proposals_truncated: {
    label: "extra alternatives trimmed",
    tip: "The agent proposed more alternative hypotheses than the run's budget allows, so the lowest-priority extras were dropped.",
  },
  falsification_proposals_truncated: {
    label: "extra alternatives trimmed",
    tip: "The agent proposed more alternative hypotheses than the run's budget allows, so the lowest-priority extras were dropped.",
  },
};

function StageWarningBadge({ code }: { code: string }) {
  const cfg = STAGE_WARNING[code];
  const label = cfg?.label ?? code.replace(/_/g, " ");
  const tip = cfg?.tip ?? "This stage was flagged for review. Open the run diagnostics for detail.";
  return (
    <Tip text={tip}>
      <span className="meta cursor-help text-amber-700">{label}</span>
    </Tip>
  );
}

function RunStatusBadge({ status }: { status: RunStatus }) {
  const map: Record<RunStatus, { badge: string; dot: string }> = {
    queued: { badge: "bg-stone-50 text-stone-600 ring-stone-200", dot: "bg-stone-400" },
    running: { badge: "bg-amber-50 text-amber-700 ring-amber-200", dot: "bg-amber-500" },
    succeeded: { badge: "bg-emerald-50 text-emerald-700 ring-emerald-200", dot: "bg-emerald-500" },
    failed: { badge: "bg-red-50 text-red-700 ring-red-200", dot: "bg-red-500" },
  };
  return (
    <span className={`badge ${map[status].badge}`}>
      <span className={`badge-dot ${map[status].dot}`} aria-hidden="true" />
      {status}
    </span>
  );
}

function StageStatusIcon({ status }: { status: StageStatus | undefined }) {
  if (status === "succeeded") {
    return (
      <svg className="text-emerald-600" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-label="succeeded">
        <path d="M20 6 9 17l-5-5" />
      </svg>
    );
  }
  if (status === "failed") {
    return (
      <svg className="text-red-600" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-label="failed">
        <path d="M18 6 6 18" />
        <path d="m6 6 12 12" />
      </svg>
    );
  }
  if (status === "running") {
    return <Spinner />;
  }
  return <span className="badge-dot bg-stone-300" aria-label="pending" />;
}

function StageTiming({ event }: { event: RunStageEvent | undefined }) {
  if (!event) {
    return <>pending</>;
  }
  if (event.status === "running") {
    return <>running…</>;
  }
  if (event.duration_ms !== null) {
    return <>{event.duration_ms} ms</>;
  }
  return <>{event.status}</>;
}

// A new nonce reapplies expand-all after an individual section was toggled.
type ToggleCommand = { open: boolean; nonce: number } | null;
const SectionToggleContext = createContext<ToggleCommand>(null);

function Chevron({ open }: { open: boolean }) {
  return (
    <svg
      className={`shrink-0 text-stone-400 transition-transform duration-150 ${open ? "rotate-90" : ""}`}
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="m9 18 6-6-6-6" />
    </svg>
  );
}

// Splits "Timeline candidates · 6" so the count reads as mono meta. The text stays the same.
function SectionTitle({ title }: { title: string }) {
  const split = title.lastIndexOf(" · ");
  if (split === -1) {
    return <span className="text-sm font-medium text-stone-900">{title}</span>;
  }
  return (
    <span className="text-sm font-medium text-stone-900">
      {title.slice(0, split)}
      <span className="font-mono text-xs font-normal tabular-nums text-stone-500">
        {title.slice(split)}
      </span>
    </span>
  );
}

function CollapsibleSection({
  title,
  defaultOpen = true,
  variant = "section",
  right,
  onOpenChange,
  children,
}: {
  title: string;
  defaultOpen?: boolean;
  variant?: "section" | "inline";
  right?: React.ReactNode;
  onOpenChange?: (open: boolean) => void;
  children: React.ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const command = useContext(SectionToggleContext);
  const seenNonce = useRef(0);

  useEffect(() => {
    if (command && command.nonce !== seenNonce.current) {
      seenNonce.current = command.nonce;
      setOpen(command.open);
    }
  }, [command]);

  useEffect(() => {
    onOpenChange?.(open);
  }, [open, onOpenChange]);

  if (variant === "inline") {
    return (
      <div>
        <button
          type="button"
          onClick={() => setOpen((value) => !value)}
          aria-expanded={open}
          className="-ml-1 flex items-center gap-1 rounded-md py-1 pl-1 pr-2 text-xs font-medium text-stone-500 transition-colors hover:text-stone-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-ink-500/40"
        >
          <Chevron open={open} />
          {title}
        </button>
        {open && <div className="mt-3">{children}</div>}
      </div>
    );
  }

  return (
    <div className="border-t border-stone-200">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className="flex w-full items-center justify-between gap-2 px-5 py-3 text-left transition-colors hover:bg-stone-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ink-500/40"
      >
        <span className="flex items-center gap-2">
          <Chevron open={open} />
          <SectionTitle title={title} />
        </span>
        {right && <span className="flex items-center gap-2">{right}</span>}
      </button>
      {open && children}
    </div>
  );
}

function Section({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: React.ReactNode;
}) {
  return (
    <section className="space-y-4">
      <div className="flex items-end justify-between gap-4">
        <div>
          <h2 className="section-title">{title}</h2>
          {description && (
            <p className="mt-1 max-w-3xl text-sm text-stone-600">{description}</p>
          )}
        </div>
      </div>
      {children}
    </section>
  );
}

function Spinner() {
  return (
    <svg
      className="inline-block shrink-0 animate-spin text-stone-400"
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="2" strokeOpacity="0.25" />
      <path d="M22 12a10 10 0 0 1-10 10" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}

type Tone = "success" | "warning" | "danger" | "neutral";

const TONE_TEXT: Record<Tone, string> = {
  success: "text-emerald-700",
  warning: "text-amber-700",
  danger: "text-red-700",
  neutral: "text-stone-600",
};

const TONE_DOT: Record<Tone, string> = {
  success: "bg-emerald-500",
  warning: "bg-amber-500",
  danger: "bg-red-500",
  neutral: "bg-stone-400",
};

// A state as a dot and a word. Used in place of colored pills.
function StateText({
  tone,
  className = "",
  children,
}: {
  tone: Tone;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <span
      className={`inline-flex items-center gap-2 whitespace-nowrap text-xs font-medium ${TONE_TEXT[tone]} ${className}`}
    >
      <span className={`badge-dot ${TONE_DOT[tone]}`} aria-hidden="true" />
      {children}
    </span>
  );
}

type IconName =
  | "arrow-left"
  | "alert-circle"
  | "alert-triangle"
  | "info"
  | "lock"
  | "check"
  | "x"
  | "corner-down-right";

const ICON_PATHS: Record<IconName, React.ReactNode> = {
  "arrow-left": (
    <>
      <path d="M19 12H5" />
      <path d="m12 19-7-7 7-7" />
    </>
  ),
  "alert-circle": (
    <>
      <circle cx="12" cy="12" r="10" />
      <path d="M12 8v4" />
      <path d="M12 16h.01" />
    </>
  ),
  "alert-triangle": (
    <>
      <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z" />
      <path d="M12 9v4" />
      <path d="M12 17h.01" />
    </>
  ),
  info: (
    <>
      <circle cx="12" cy="12" r="10" />
      <path d="M12 16v-4" />
      <path d="M12 8h.01" />
    </>
  ),
  lock: (
    <>
      <rect width="18" height="11" x="3" y="11" rx="2" ry="2" />
      <path d="M7 11V7a5 5 0 0 1 10 0v4" />
    </>
  ),
  check: <path d="M20 6 9 17l-5-5" />,
  x: (
    <>
      <path d="M18 6 6 18" />
      <path d="m6 6 12 12" />
    </>
  ),
  "corner-down-right": (
    <>
      <path d="m15 10 5 5-5 5" />
      <path d="M4 4v7a4 4 0 0 0 4 4h12" />
    </>
  ),
};

// Lucide line icons: one stroke, and the color of the surrounding text role.
function Icon({
  name,
  size = 16,
  className = "text-stone-400",
  label,
}: {
  name: IconName;
  size?: number;
  className?: string;
  label?: string;
}) {
  return (
    <svg
      className={`shrink-0 ${className}`}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    >
      {ICON_PATHS[name]}
    </svg>
  );
}

// One timestamp format for the page: 2026-05-09 14:32, local time.
function formatTimestamp(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  const pad = (part: number) => String(part).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}
