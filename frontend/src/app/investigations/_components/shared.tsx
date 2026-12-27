import type { InvestigationSummary } from "@/lib/api";

const STATUSES = {
  concluded: { label: "Concluded", dot: "bg-stone-500" },
  inconclusive: { label: "Inconclusive", dot: "bg-amber-500" },
  failed: { label: "Failed", dot: "bg-red-600" },
};

export function StatusTag({ status }: { status: InvestigationSummary["status"] }) {
  const { label, dot } = STATUSES[status];
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap text-xs text-stone-700">
      <span aria-hidden className={`badge-dot ${dot}`} />
      {label}
    </span>
  );
}

export function LoadError({
  title,
  error,
  onRetry,
}: {
  title: string;
  error: Error;
  onRetry: () => void;
}) {
  return (
    <div role="alert" className="card-padded flex flex-wrap items-center justify-between gap-4">
      <div>
        <p className="flex items-center gap-2 text-sm font-medium text-stone-900">
          <span aria-hidden className="badge-dot bg-red-600" />
          {title}
        </p>
        <p className="mt-1 pl-4 text-sm text-red-700">{error.message}</p>
      </div>
      <button type="button" className="button-secondary" onClick={onRetry}>
        Retry
      </button>
    </div>
  );
}

export function formatDuration(seconds: number): string {
  if (seconds < 1) return `${Math.round(seconds * 1000)} ms`;
  const whole = Math.round(seconds);
  if (whole < 60) return `${seconds.toFixed(1)} s`;
  const rest = whole % 60;
  return `${Math.floor(whole / 60)} min${rest ? ` ${rest} s` : ""}`;
}

export const formatSaved = (iso: string) =>
  new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });

export const formatCategory = (category: string) => category.replaceAll("_", " ");
