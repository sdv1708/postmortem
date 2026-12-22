"use client";

import { useMemo } from "react";
import type {
  Artifact,
  RetrievalBudgetExceededDetail,
} from "@/lib/api";
import { SourceTypeBadge } from "./badges";

const textEncoder = new TextEncoder();

export function formatInformationalSize(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KiB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`;
}

export function AnalysisEvidenceSelector({
  artifacts,
  selectedIds,
  disabled = false,
  onToggle,
  onSelectAll,
  onClearSelection,
}: {
  artifacts: Artifact[];
  selectedIds: string[];
  disabled?: boolean;
  onToggle: (artifactId: string) => void;
  onSelectAll: () => void;
  onClearSelection: () => void;
}) {
  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);

  const artifactSizes = useMemo(
    () =>
      artifacts.map((artifact) => ({
        artifact,
        bytes: textEncoder.encode(artifact.body).length,
      })),
    [artifacts],
  );

  const summary = useMemo(() => {
    let lines = 0;
    let bytes = 0;
    for (const entry of artifactSizes) {
      if (selectedSet.has(entry.artifact.id)) {
        lines += entry.artifact.line_count;
        bytes += entry.bytes;
      }
    }
    return { lines, bytes };
  }, [artifactSizes, selectedSet]);

  if (artifacts.length === 0) {
    return (
      <p className="mt-1 text-sm text-stone-600">
        Add at least one piece of evidence before starting a run.
      </p>
    );
  }

  const selectedCount = selectedIds.length;
  const totalCount = artifacts.length;
  const allSelected = selectedCount === totalCount;
  const noneSelected = selectedCount === 0;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <p className="text-sm tabular-nums text-stone-900">
            {selectedCount} of {totalCount} artifact{totalCount === 1 ? "" : "s"} selected
            {" · "}
            {summary.lines.toLocaleString()} line{summary.lines === 1 ? "" : "s"}
            {" · "}
            {formatInformationalSize(summary.bytes)}
          </p>
          <p className="text-xs text-stone-500">
            Informational size only. The server checks retrieval chunk budgets.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onSelectAll}
            disabled={disabled || allSelected}
            className="button-secondary h-8 px-3 text-xs"
          >
            Select all
          </button>
          <button
            type="button"
            onClick={onClearSelection}
            disabled={disabled || noneSelected}
            className="button-secondary h-8 px-3 text-xs"
          >
            Clear selection
          </button>
        </div>
      </div>

      <ul
        aria-label="Evidence artifacts for analysis run"
        className="divide-y divide-stone-200 overflow-hidden rounded-lg border border-stone-200 bg-white"
      >
        {artifactSizes.map(({ artifact, bytes }) => {
          const checked = selectedSet.has(artifact.id);
          return (
            <li key={artifact.id}>
              <label className="flex cursor-pointer items-center justify-between gap-3 px-4 py-3 transition-colors hover:bg-stone-50">
                <span className="flex min-w-0 items-center gap-3">
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={disabled}
                    onChange={() => onToggle(artifact.id)}
                    className="h-4 w-4 shrink-0 rounded border-stone-300 p-0"
                  />
                  <span className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
                    <span className="truncate text-sm font-medium text-stone-900">
                      {artifact.source_name}
                    </span>
                    <SourceTypeBadge sourceType={artifact.source_type} />
                    {artifact.included_in_analysis_run && (
                      <span className="inline-flex items-center gap-1 text-xs text-stone-500">
                        <LockIcon />
                        Locked (prior run)
                      </span>
                    )}
                  </span>
                </span>
                <span className="meta shrink-0">
                  {artifact.line_count.toLocaleString()} line
                  {artifact.line_count === 1 ? "" : "s"} · {formatInformationalSize(bytes)}
                </span>
              </label>
            </li>
          );
        })}
      </ul>

      {noneSelected && (
        <p role="status" className="text-xs font-medium text-amber-700">
          Select at least one artifact to start an analysis run.
        </p>
      )}
    </div>
  );
}

// Line icons: lucide, stroke 1.5, muted text role.
function LockIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden className="shrink-0 text-stone-400">
      <rect x="4" y="11" width="16" height="10" rx="2" />
      <path d="M8 11V7a4 4 0 0 1 8 0v4" />
    </svg>
  );
}

function CheckIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden className="shrink-0 text-stone-400">
      <path d="M20 6 9 17l-5-5" />
    </svg>
  );
}

export function RetrievalBudgetErrorPanel({
  detail,
  selectedIds,
  onDeselectArtifacts,
  onRetryWithSelected,
  isRetrying = false,
}: {
  detail: RetrievalBudgetExceededDetail;
  selectedIds: string[];
  onDeselectArtifacts: (artifactIds: string[]) => void;
  onRetryWithSelected?: () => void;
  isRetrying?: boolean;
}) {
  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);
  const oversizedSelectedIds = useMemo(
    () =>
      detail.artifacts
        .filter((item) => item.exceeds_limit && selectedSet.has(item.artifact_id))
        .map((item) => item.artifact_id),
    [detail.artifacts, selectedSet],
  );
  const canQuickRetry =
    selectedIds.length > 0 &&
    detail.artifacts.some((item) => !selectedSet.has(item.artifact_id));

  return (
    <div
      role="alert"
      className="space-y-4 rounded-xl border border-stone-200 bg-white p-4 text-sm text-stone-900 shadow-[inset_2px_0_0_#dc2626]"
    >
      <div className="space-y-1">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span aria-hidden className="badge-dot bg-red-600" />
          <h3 className="text-sm font-medium text-red-700">Retrieval budget exceeded</h3>
          <span className="meta text-stone-700">
            {detail.actual_chunks} / {detail.limit} chunks
          </span>
          <code className="meta">{detail.budget}</code>
        </div>
        <p className="pl-4 text-sm leading-6 text-stone-600">{detail.message}</p>
      </div>

      {detail.artifacts.length > 0 && (
        <div className="space-y-2">
          <p className="label">
            Chunk breakdown by artifact ({detail.chunking_strategy})
          </p>
          <ul className="divide-y divide-stone-200 rounded-md border border-stone-200">
            {detail.artifacts.map((item) => {
              const isSelected = selectedSet.has(item.artifact_id);
              return (
                <li
                  key={item.artifact_id}
                  className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs"
                >
                  <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
                    <span className="truncate font-medium text-stone-900">
                      {item.source_name}
                    </span>
                    <span className="meta">
                      {item.chunk_count} chunk{item.chunk_count === 1 ? "" : "s"} ·{" "}
                      {item.line_count.toLocaleString()} lines
                    </span>
                    {item.exceeds_limit && (
                      <span className="badge bg-red-50 text-red-700 ring-red-200">
                        exceeds {detail.limit}-chunk limit
                      </span>
                    )}
                  </div>
                  {isSelected ? (
                    <button
                      type="button"
                      onClick={() => onDeselectArtifacts([item.artifact_id])}
                      className="button-secondary h-8 px-3 text-xs"
                    >
                      Deselect {item.source_name}
                    </button>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-xs text-stone-500">
                      <CheckIcon />
                      Deselected
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-stone-600">
          Deselect oversized or lower-priority artifacts above, then retry. You do not need to
          reload or recreate the incident.
        </p>
        <div className="flex flex-wrap items-center gap-2">
          {oversizedSelectedIds.length > 0 && (
            <button
              type="button"
              onClick={() => onDeselectArtifacts(oversizedSelectedIds)}
              className="button-secondary h-8 px-3 text-xs"
            >
              Deselect oversized ({oversizedSelectedIds.length})
            </button>
          )}
          {onRetryWithSelected && canQuickRetry && (
            <button
              type="button"
              disabled={isRetrying}
              onClick={onRetryWithSelected}
              className="button-primary h-8 px-3 text-xs"
            >
              {isRetrying ? "Retrying…" : "Retry with selected evidence"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
