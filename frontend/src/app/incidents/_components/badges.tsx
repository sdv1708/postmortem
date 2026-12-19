import type { ArtifactSourceType, IncidentStatus, Severity } from "@/lib/api";

export const ARTIFACT_SOURCE_TYPES: Array<{
  value: ArtifactSourceType;
  label: string;
}> = [
  { value: "incident_notes", label: "Incident notes" },
  { value: "logs", label: "Logs" },
  { value: "stack_trace", label: "Stack trace" },
  { value: "deployment_notes", label: "Deployment notes" },
  { value: "other", label: "Other" },
];

export function artifactSourceTypeLabel(sourceType: ArtifactSourceType | string): string {
  return (
    ARTIFACT_SOURCE_TYPES.find((source) => source.value === sourceType)?.label ??
    sourceType
  );
}

// A source type is a category, not a state. One quiet neutral tag for every type.
export function SourceTypeBadge({
  sourceType,
}: {
  sourceType: ArtifactSourceType | string;
}) {
  return (
    <span className="badge bg-stone-100 text-stone-700 ring-stone-200">
      {artifactSourceTypeLabel(sourceType)}
    </span>
  );
}

// Severity: a dot carries the color, the raw value stays as mono text.
const SEVERITY_DOT: Record<Severity, string> = {
  sev0: "bg-red-600",
  sev1: "bg-red-500",
  sev2: "bg-amber-500",
  sev3: "bg-stone-400",
  sev4: "bg-stone-300",
};

export function SeverityBadge({ severity }: { severity: Severity | null }) {
  if (!severity) {
    return (
      <span className="inline-flex items-center gap-2 whitespace-nowrap font-mono text-xs tabular-nums text-stone-500">
        <span aria-hidden className="badge-dot bg-stone-300" />
        unspecified
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap font-mono text-xs tabular-nums text-stone-700">
      <span aria-hidden className={`badge-dot ${SEVERITY_DOT[severity]}`} />
      {severity}
    </span>
  );
}

// Status: a dot plus the raw status text.
const STATUS_DOT: Record<IncidentStatus, string> = {
  open: "bg-red-500",
  investigating: "bg-amber-500",
  mitigated: "bg-ink-600",
  resolved: "bg-emerald-500",
  closed: "bg-stone-400",
};

export function StatusBadge({ status }: { status: IncidentStatus }) {
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap text-xs text-stone-700">
      <span aria-hidden className={`badge-dot ${STATUS_DOT[status]}`} />
      {status}
    </span>
  );
}
