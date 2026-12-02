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
      <p className="mt-1 text-sm text-slate-600">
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
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="space-y-0.5">
          <p className="text-xs font-medium text-slate-700">
            {selectedCount} of {totalCount} artifact{totalCount === 1 ? "" : "s"} selected
            {" · "}
            {summary.lines.toLocaleString()} line{summary.lines === 1 ? "" : "s"}
            {" · "}
            {formatInformationalSize(summary.bytes)}
          </p>
          <p className="text-xs text-slate-500">
            Informational size only — retrieval chunk budgets are validated on the server.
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
        className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-slate-50/40"
      >
        {artifactSizes.map(({ artifact, bytes }) => {
          const checked = selectedSet.has(artifact.id);
          return (
            <li key={artifact.id}>
              <label className="flex cursor-pointer items-center justify-between gap-3 px-3.5 py-2.5 transition hover:bg-slate-50">
                <span className="flex min-w-0 items-center gap-3">
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={disabled}
                    onChange={() => onToggle(artifact.id)}
                    className="h-4 w-4 shrink-0 rounded border-slate-300 p-0 text-indigo-600 shadow-none focus:ring-indigo-500/30"
                  />
                  <span className="min-w-0">
                    <span className="flex flex-wrap items-center gap-2">
                      <span className="truncate text-sm font-medium text-slate-900">
                        {artifact.source_name}
                      </span>
                      <SourceTypeBadge sourceType={artifact.source_type} />
                      {artifact.included_in_analysis_run && (
                        <span className="badge bg-amber-50 text-amber-700 ring-amber-200">
                          Locked (prior run)
                        </span>
                      )}
                    </span>
                  </span>
                </span>
                <span className="shrink-0 text-xs tabular-nums text-slate-500">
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
      className="space-y-3 rounded-lg border border-rose-200 bg-rose-50/80 p-4 text-sm text-rose-900"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold text-rose-900">
              Retrieval budget exceeded
            </h3>
            <span className="badge bg-rose-100 text-rose-800 ring-rose-300 tabular-nums">
              {detail.actual_chunks} / {detail.limit} chunks
            </span>
            <span className="badge bg-white text-rose-700 ring-rose-200 font-mono">
              {detail.budget}
            </span>
          </div>
          <p className="text-xs leading-relaxed text-rose-800">{detail.message}</p>
        </div>
      </div>

      {detail.artifacts.length > 0 && (
        <div className="space-y-1.5">
          <p className="text-xs font-semibold text-rose-900">
            Chunk breakdown by artifact ({detail.chunking_strategy})
          </p>
          <ul className="divide-y divide-rose-200/70 rounded-lg border border-rose-200 bg-white">
            {detail.artifacts.map((item) => {
              const isSelected = selectedSet.has(item.artifact_id);
              return (
                <li
                  key={item.artifact_id}
                  className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs"
                >
                  <div className="flex min-w-0 flex-wrap items-center gap-2">
                    <span className="truncate font-medium text-slate-900">
                      {item.source_name}
                    </span>
                    <span className="tabular-nums text-slate-500">
                      {item.chunk_count} chunk{item.chunk_count === 1 ? "" : "s"} ·{" "}
                      {item.line_count.toLocaleString()} lines
                    </span>
                    {item.exceeds_limit && (
                      <span className="badge bg-rose-100 text-rose-800 ring-rose-300">
                        exceeds {detail.limit}-chunk limit
                      </span>
                    )}
                  </div>
                  {isSelected ? (
                    <button
                      type="button"
                      onClick={() => onDeselectArtifacts([item.artifact_id])}
                      className="button-secondary h-7 px-2.5 text-xs"
                    >
                      Deselect {item.source_name}
                    </button>
                  ) : (
                    <span className="text-xs font-medium text-emerald-700">Deselected</span>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
        <p className="text-xs text-rose-800">
          Deselect oversized or lower-priority artifacts above and retry without reloading or
          recreating the incident.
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
              {isRetrying ? "Retrying..." : "Retry with selected evidence"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
