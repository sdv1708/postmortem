"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, type Severity } from "@/lib/api";

const SEVERITIES: Array<{ value: Severity; label: string; hint: string }> = [
  { value: "sev0", label: "sev0", hint: "Critical, full outage" },
  { value: "sev1", label: "sev1", hint: "Major, core feature down" },
  { value: "sev2", label: "sev2", hint: "Significant degradation" },
  { value: "sev3", label: "sev3", hint: "Minor, limited impact" },
  { value: "sev4", label: "sev4", hint: "Trivial, cosmetic" },
];

export default function NewIncidentPage() {
  const router = useRouter();
  const [title, setTitle] = useState("");
  const [summary, setSummary] = useState("");
  const [severity, setSeverity] = useState<Severity | "">("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<Error | null>(null);

  async function submit() {
    const trimmedTitle = title.trim();
    if (isSubmitting || !trimmedTitle) {
      return;
    }
    setIsSubmitting(true);
    setError(null);

    try {
      const incident = await api.createIncident({
        title: trimmedTitle,
        summary: summary.trim() || null,
        severity: severity || null,
      });
      router.push(`/incidents/${incident.id}`);
    } catch (err) {
      setError(err instanceof Error ? err : new Error("Failed to create incident"));
      setIsSubmitting(false);
    }
  }

  return (
    <div className="max-w-2xl">
      <Link
        href="/incidents"
        className="inline-flex items-center gap-2 rounded-md text-sm text-stone-500 transition-colors hover:text-stone-900"
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <path d="M19 12H5" />
          <path d="m12 19-7-7 7-7" />
        </svg>
        Incidents
      </Link>
      <h1 className="page-title mt-4">New incident</h1>
      <p className="mt-2 text-sm text-stone-600">
        Record the basics now, then attach evidence on the next page
      </p>

      <form
        className="card mt-8"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <div className="space-y-6 p-5">
          <label className="block">
            <span className="text-sm font-medium text-stone-900">Title</span>
            <input
              className="mt-2"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              required
              placeholder="API 500s spiking after 14:28 deploy"
            />
            <span className="mt-2 block text-xs text-stone-500">A short headline</span>
          </label>

          <label className="block">
            <span className="text-sm font-medium text-stone-900">Severity</span>
            <select
              className="mt-2"
              value={severity}
              onChange={(e) => setSeverity(e.target.value as Severity | "")}
            >
              <option value="">Not set</option>
              {SEVERITIES.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}: {s.hint}
                </option>
              ))}
            </select>
          </label>

          <label className="block">
            <span className="flex items-baseline justify-between gap-4">
              <span className="text-sm font-medium text-stone-900">Summary</span>
              <span className="text-xs text-stone-500">Optional</span>
            </span>
            <textarea
              className="mt-2"
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
              rows={5}
              placeholder="Error rate rose after the 14:28 deploy and fell after the rollback"
            />
          </label>

          {error && (
            <div className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
              <span aria-hidden className="badge-dot mt-2 bg-red-600" />
              {error.message}
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 border-t border-stone-200 px-5 py-4">
          <button
            type="submit"
            disabled={isSubmitting || !title.trim()}
            className="button-primary"
          >
            {isSubmitting ? "Creating…" : "Create incident"}
          </button>
          <Link href="/incidents" className="button-secondary">
            Cancel
          </Link>
        </div>
      </form>
    </div>
  );
}
