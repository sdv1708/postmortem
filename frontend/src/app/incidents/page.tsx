"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, type Incident, type ScenarioSummary } from "@/lib/api";
import { SeverityBadge, StatusBadge } from "./_components/badges";

export default function IncidentsPage() {
  const router = useRouter();
  const [incidents, setIncidents] = useState<Incident[] | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [scenarios, setScenarios] = useState<ScenarioSummary[]>([]);
  const [seeding, setSeeding] = useState<string | null>(null);
  const [seedError, setSeedError] = useState<string | null>(null);
  const [deletingIncidentId, setDeletingIncidentId] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [demoOpen, setDemoOpen] = useState(true);

  useEffect(() => {
    let active = true;

    api
      .listIncidents()
      .then((items) => {
        if (active) {
          setIncidents(items);
        }
      })
      .catch((err: Error) => {
        if (active) {
          setError(err);
        }
      });

    api
      .listScenarios()
      .then((items) => {
        if (active) {
          setScenarios(items);
        }
      })
      .catch(() => {
        // The demo-seed affordance is optional; ignore if scenarios can't load.
      });

    return () => {
      active = false;
    };
  }, []);

  async function seedScenario(scenarioId: string) {
    setSeeding(scenarioId);
    setSeedError(null);
    try {
      const result = await api.seedScenario(scenarioId);
      router.push(`/incidents/${result.incident_id}`);
    } catch (err) {
      setSeedError(err instanceof Error ? err.message : "Failed to seed the scenario");
      setSeeding(null);
    }
  }

  async function deleteIncident(incident: Incident) {
    if (!window.confirm(`Delete "${incident.title}"?`)) {
      return;
    }
    setDeletingIncidentId(incident.id);
    setDeleteError(null);
    try {
      await api.deleteIncident(incident.id);
      setIncidents((items) => items?.filter((item) => item.id !== incident.id) ?? null);
    } catch (err) {
      setDeleteError(err instanceof Error ? err.message : "Failed to delete incident");
    } finally {
      setDeletingIncidentId(null);
    }
  }

  return (
    <div className="space-y-8">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="page-title">Incidents</h1>
          <p className="mt-2 text-sm text-stone-600">
            Open an incident to attach evidence and start an analysis run
          </p>
        </div>
        <Link href="/incidents/new" className="button-primary">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
            <path d="M12 5v14" />
            <path d="M5 12h14" />
          </svg>
          New incident
        </Link>
      </header>

      {scenarios.length > 0 && (
        <section className="overflow-hidden rounded-xl border border-stone-200 bg-stone-50">
          <div className="flex flex-wrap items-start justify-between gap-4 px-5 py-4">
            <div>
              <h2 className="text-sm font-medium text-stone-900">Seed a synthetic incident</h2>
              <p className="mt-1 max-w-prose text-sm leading-6 text-stone-600">
                Load a file-based scenario with its evidence and run the full analysis:
                ranked hypotheses, exact citations and a postmortem. No production logs are used.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setDemoOpen((value) => !value)}
              aria-expanded={demoOpen}
              className="inline-flex h-8 items-center gap-2 rounded-lg px-2 text-sm text-stone-600 transition-colors hover:bg-stone-100 hover:text-stone-900"
            >
              <svg
                className={`transition-transform ${demoOpen ? "rotate-90" : ""}`}
                width="16" height="16" viewBox="0 0 24 24" fill="none"
                stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="m9 18 6-6-6-6" />
              </svg>
              {demoOpen
                ? "Hide scenarios"
                : `Show ${scenarios.length} scenario${scenarios.length === 1 ? "" : "s"}`}
            </button>
          </div>
          {seedError && (
            <p className="flex items-center gap-2 px-5 pb-4 text-sm text-red-700">
              <span aria-hidden className="badge-dot bg-red-600" />
              {seedError}
            </p>
          )}
          {demoOpen && (
            <ul className="divide-y divide-stone-200 border-t border-stone-200">
              {scenarios.map((scenario) => (
                <li
                  key={scenario.id}
                  className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 px-5 py-4"
                >
                  <div className="min-w-0 flex-1 basis-80">
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                      <h3 className="text-sm font-medium text-stone-900">{scenario.title}</h3>
                      {scenario.severity && <SeverityBadge severity={scenario.severity} />}
                      <span className="meta">
                        {scenario.evidence_count} evidence file
                        {scenario.evidence_count === 1 ? "" : "s"}
                      </span>
                    </div>
                    {scenario.ambiguity_notes && (
                      <p className="mt-1 line-clamp-2 text-sm leading-6 text-stone-600">
                        {scenario.ambiguity_notes}
                      </p>
                    )}
                  </div>
                  <button
                    type="button"
                    className="button-secondary shrink-0"
                    disabled={seeding !== null}
                    onClick={() => seedScenario(scenario.id)}
                  >
                    {seeding === scenario.id ? "Seeding…" : "Seed demo scenario"}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {!incidents && !error && <ListSkeleton />}

      {error && (
        <div className="card-padded">
          <div className="flex items-center gap-2">
            <span aria-hidden className="badge-dot bg-red-600" />
            <h3 className="text-sm font-medium text-stone-900">Could not reach the backend</h3>
          </div>
          <p className="mt-1 pl-4 text-sm text-stone-600">
            The incident list did not load. Check that the backend is running and that your API
            token is configured.
          </p>
        </div>
      )}

      {incidents && incidents.length === 0 && <EmptyState />}

      {deleteError && (
        <div className="card-padded">
          <div className="flex items-center gap-2">
            <span aria-hidden className="badge-dot bg-red-600" />
            <h3 className="text-sm font-medium text-stone-900">Could not delete incident</h3>
          </div>
          <p className="mt-1 pl-4 text-sm text-stone-600">{deleteError}</p>
        </div>
      )}

      {incidents && incidents.length > 0 && (
        <div className="card overflow-hidden">
          <div
            aria-hidden
            className={`hidden h-9 items-center border-b border-stone-200 bg-stone-50 px-5 text-xs text-stone-500 xl:grid ${ROW_COLUMNS}`}
          >
            <span>Incident</span>
            <span>Severity</span>
            <span>Status</span>
            <span className="text-right">Created</span>
            <span />
          </div>
          <ul className="divide-y divide-stone-200">
            {incidents.map((incident) => (
              <li
                key={incident.id}
                className={`flex flex-col gap-3 px-5 py-4 transition-colors hover:bg-stone-50 xl:grid xl:h-16 xl:items-center xl:py-0 ${ROW_COLUMNS}`}
              >
                <div className="min-w-0">
                  <Link
                    href={`/incidents/${incident.id}`}
                    className="block rounded-sm text-stone-900 transition-colors hover:text-ink-700"
                  >
                    <h2 className="truncate text-sm font-medium">{incident.title}</h2>
                  </Link>
                  {incident.summary && (
                    <p className="mt-1 truncate text-sm text-stone-500 xl:mt-0">
                      {incident.summary}
                    </p>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2 xl:contents">
                  <SeverityBadge severity={incident.severity} />
                  <StatusBadge status={incident.status} />
                  <time
                    dateTime={incident.created_at}
                    title={incident.created_at}
                    className="meta xl:text-right"
                  >
                    {formatRelative(incident.created_at)}
                  </time>
                  <div className="ml-auto flex items-center gap-1 xl:ml-0 xl:justify-end">
                    <Link href={`/incidents/${incident.id}`} className="button-secondary h-8 px-3">
                      Open
                    </Link>
                    <button
                      type="button"
                      className="inline-flex h-8 items-center rounded-lg px-3 text-sm text-stone-500 transition-colors hover:bg-red-50 hover:text-red-700 disabled:cursor-not-allowed disabled:text-stone-300 disabled:hover:bg-transparent"
                      disabled={deletingIncidentId !== null}
                      onClick={() => {
                        void deleteIncident(incident);
                      }}
                    >
                      {deletingIncidentId === incident.id ? "Deleting…" : "Delete"}
                    </button>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

// One column template for the header row and every incident row (from xl up).
const ROW_COLUMNS =
  "xl:grid-cols-[minmax(0,1fr)_112px_120px_104px_136px] xl:gap-x-4";

function ListSkeleton() {
  return (
    <div className="card overflow-hidden" aria-hidden>
      <ul className="divide-y divide-stone-200">
        {[0, 1, 2, 3].map((i) => (
          <li key={i} className="flex h-16 items-center gap-4 px-5">
            <div className="flex-1 space-y-2">
              <div className="h-3 w-1/2 rounded bg-stone-100" />
              <div className="h-3 w-3/4 rounded bg-stone-100" />
            </div>
            <div className="h-3 w-16 rounded bg-stone-100" />
            <div className="h-3 w-12 rounded bg-stone-100" />
          </li>
        ))}
      </ul>
    </div>
  );
}

function EmptyState() {
  return (
    <div className="card-padded">
      <p className="text-sm font-medium text-stone-900">No incidents yet</p>
      <p className="mt-1 text-sm text-stone-600">
        Use New incident to record one, then attach its logs and notes as evidence.
      </p>
    </div>
  );
}

function formatRelative(iso: string) {
  const date = new Date(iso);
  const diff = Date.now() - date.getTime();
  const minutes = Math.floor(diff / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 7) return `${days}d ago`;
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}
