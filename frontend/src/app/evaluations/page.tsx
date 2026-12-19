"use client";

import Link from "next/link";
import { Fragment, useCallback, useEffect, useState, type ReactNode } from "react";
import {
  api,
  type EvaluationRun,
  type JudgeScores,
  type ScenarioSummary,
} from "@/lib/api";

export default function EvaluationsPage() {
  const [runs, setRuns] = useState<EvaluationRun[] | null>(null);
  const [scenarios, setScenarios] = useState<ScenarioSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [runningAll, setRunningAll] = useState(false);
  const [runningScenario, setRunningScenario] = useState<string | null>(null);
  const [groupOpen, setGroupOpen] = useState(true);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  const loadInitial = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const [items, scns] = await Promise.all([api.listEvaluations(), api.listScenarios()]);
      setRuns(items);
      setScenarios(scns);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load evaluations");
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    setIsLoading(true);
    setError(null);
    Promise.all([api.listEvaluations(), api.listScenarios()])
      .then(([items, scns]) => {
        if (!active) return;
        setRuns(items);
        setScenarios(scns);
      })
      .catch((err: Error) => {
        if (active) setError(err.message);
      })
      .finally(() => {
        if (active) setIsLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function refresh() {
    setRuns(await api.listEvaluations());
  }

  async function runAll() {
    setRunningAll(true);
    setError(null);
    try {
      await api.runEvaluations();
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to run evaluations");
    } finally {
      setRunningAll(false);
    }
  }

  async function runScenario(scenarioId: string) {
    setRunningScenario(scenarioId);
    setError(null);
    try {
      await api.runEvaluations(scenarioId);
      await refresh();
      setExpanded((prev) => new Set(prev).add(scenarioId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to run evaluation");
    } finally {
      setRunningScenario(null);
    }
  }

  function toggleScenario(scenarioId: string) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(scenarioId)) next.delete(scenarioId);
      else next.add(scenarioId);
      return next;
    });
  }

  // The API returns newest first. Keep the first row for each scenario and mode.
  const latestByKey = new Map<string, EvaluationRun>();
  const titleById = new Map<string, string>();
  const order: string[] = [];
  // Include fixtures that have never run.
  for (const scenario of scenarios ?? []) {
    order.push(scenario.id);
    titleById.set(scenario.id, scenario.title);
  }
  const incidentEvals: EvaluationRun[] = [];
  const seenIncidents = new Set<string>();
  for (const run of runs ?? []) {
    if (run.evaluation_kind === "incident") {
      const key = run.incident_id ?? run.id;
      if (!seenIncidents.has(key)) {
        seenIncidents.add(key);
        incidentEvals.push(run);
      }
      continue;
    }
    const key = `${run.scenario_id}::${run.analysis_mode}`;
    if (!latestByKey.has(key)) latestByKey.set(key, run);
    if (!order.includes(run.scenario_id)) order.push(run.scenario_id);
    if (!titleById.has(run.scenario_id)) titleById.set(run.scenario_id, run.scenario_title);
  }
  const comparisons = order.map((scenarioId) => ({
    scenarioId,
    title: titleById.get(scenarioId) ?? scenarioId,
    multiPass: latestByKey.get(`${scenarioId}::multi_pass`) ?? null,
    builderOnly: latestByKey.get(`${scenarioId}::builder_only`) ?? null,
  }));

  const loading = isLoading && runs === null && scenarios === null;

  return (
    <div className="space-y-8">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-2">
          <h1 className="page-title">Evaluations</h1>
          <p className="max-w-prose text-sm text-stone-600">
            Each demo scenario is analyzed twice with the same constraints. Multi-pass is the full
            analysis. Builder-only is a baseline that skips the falsification round. The comparison
            shows what the falsification round adds, and what it costs.
          </p>
        </div>
        <button
          type="button"
          className="button-primary"
          disabled={runningAll || runningScenario !== null}
          onClick={runAll}
        >
          {runningAll ? "Running…" : "Run all evaluations"}
        </button>
      </header>

      {error && (
        <div className="card-padded flex flex-wrap items-center justify-between gap-4 border-red-200">
          <p className="text-sm text-red-700">{error}</p>
          {runs === null && scenarios === null && (
            <button type="button" className="button-secondary" onClick={() => void loadInitial()}>
              Retry
            </button>
          )}
        </div>
      )}

      {loading && <p className="text-sm text-stone-500">Loading evaluations…</p>}

      {!loading && !error && comparisons.length === 0 && (
        <div className="card px-5 py-10 text-center">
          <h3 className="text-sm font-medium text-stone-900">No demo scenarios available</h3>
          <p className="mt-1 text-sm text-stone-600">No scenarios were found to evaluate</p>
        </div>
      )}

      {comparisons.length > 0 && (
        <section className="space-y-4">
          <GroupHeader
            title="Demo scenarios"
            count={comparisons.length}
            caption="Graded against ground truth"
            open={groupOpen}
            onToggle={() => setGroupOpen((open) => !open)}
          />

          {groupOpen && (
            <>
              <Legend />
              <div className="space-y-3">
                {comparisons.map((comparison) => (
                  <ComparisonCard
                    key={comparison.scenarioId}
                    {...comparison}
                    open={expanded.has(comparison.scenarioId)}
                    onToggle={() => toggleScenario(comparison.scenarioId)}
                    running={runningScenario === comparison.scenarioId}
                    disabled={runningAll || runningScenario !== null}
                    onRun={() => runScenario(comparison.scenarioId)}
                  />
                ))}
              </div>
            </>
          )}
        </section>
      )}

      {!loading && <IncidentEvaluations evals={incidentEvals} />}
    </div>
  );
}

function GroupHeader({
  title,
  count,
  caption,
  open,
  onToggle,
}: {
  title: string;
  count: number;
  caption: string;
  open: boolean;
  onToggle: () => void;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-stone-200 pb-3">
      <h2>
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={open}
          className="-ml-1 flex items-center gap-2 rounded-md px-1 text-left transition-colors hover:text-stone-700"
        >
          <Chevron open={open} />
          <span className="section-title">{title}</span>
          <span className="meta">{count}</span>
        </button>
      </h2>
      <p className="text-xs text-stone-500">{caption}</p>
    </div>
  );
}

// Real incidents lack a reference answer and a paired baseline.
function IncidentEvaluations({ evals }: { evals: EvaluationRun[] }) {
  const [open, setOpen] = useState(true);
  return (
    <section className="space-y-4">
      <GroupHeader
        title="Your incidents"
        count={evals.length}
        caption="Checks and a judge score, no ground truth"
        open={open}
        onToggle={() => setOpen((o) => !o)}
      />

      {open &&
        (evals.length === 0 ? (
          <p className="max-w-prose text-sm text-stone-500">
            No incident evaluations yet. Open an incident with a succeeded analysis run and choose{" "}
            <span className="font-medium text-stone-700">Run evaluation</span> to grade it against
            the checks.
          </p>
        ) : (
          <div className="space-y-3">
            {evals.map((run) => (
              <IncidentEvalCard key={run.id} run={run} />
            ))}
          </div>
        ))}
    </section>
  );
}

function IncidentEvalCard({ run }: { run: EvaluationRun }) {
  return (
    <section className="card overflow-hidden">
      <div className="flex flex-wrap items-start justify-between gap-4 px-5 py-3">
        <div className="flex min-w-0 flex-col gap-1">
          <h3 className="truncate text-sm font-medium text-stone-900">{run.scenario_title}</h3>
          <p className="text-xs text-stone-500">
            Evaluated{" "}
            <span className="font-mono tabular-nums">
              {new Date(run.created_at).toLocaleString()}
            </span>
            , no ground truth
          </p>
        </div>
        {run.incident_id && (
          <Link
            href={`/incidents/${run.incident_id}`}
            className="button-secondary h-8 shrink-0 px-3 text-xs"
          >
            Open incident
          </Link>
        )}
      </div>
      <div className="border-t border-stone-200">
        <RunTable variant="incident" columns={[{ key: "run", label: "This run", run }]} />
      </div>
    </section>
  );
}

// Keep the display order consistent with the reference-free judge rubric.
const REFERENCE_FREE_DIMENSIONS: ReadonlyArray<{ key: string; label: string }> = [
  { key: "evidence_grounding", label: "Evidence grounding" },
  { key: "internal_consistency", label: "Internal consistency" },
  { key: "uncertainty_honesty", label: "Uncertainty honesty" },
  { key: "explanatory_coverage", label: "Explanatory coverage" },
];

function Legend() {
  return (
    <dl className="flex flex-wrap items-center gap-x-6 gap-y-2 text-xs text-stone-600">
      <div className="inline-flex items-center gap-2">
        <span aria-hidden className="badge-dot bg-ink-600" />
        <dt className="font-medium text-stone-900">Multi-pass:</dt>
        <dd>the full analysis</dd>
      </div>
      <div className="inline-flex items-center gap-2">
        <span aria-hidden className="badge-dot bg-stone-400" />
        <dt className="font-medium text-stone-900">Builder-only:</dt>
        <dd>baseline without the falsification round</dd>
      </div>
      <div className="inline-flex items-center gap-2">
        <dt className="font-medium text-stone-900">Checks:</dt>
        <dd className="inline-flex items-center gap-2">
          rule-based,
          <span aria-hidden className="badge-dot bg-emerald-600" /> pass
          <span aria-hidden className="badge-dot bg-red-600" /> fail
        </dd>
      </div>
      <div className="inline-flex items-center gap-2">
        <dt className="font-medium text-stone-900">Judge:</dt>
        <dd>a model score for quality, never used for citations</dd>
      </div>
    </dl>
  );
}

function ComparisonCard({
  scenarioId,
  title,
  multiPass,
  builderOnly,
  open,
  onToggle,
  running,
  disabled,
  onRun,
}: {
  scenarioId: string;
  title: string;
  multiPass: EvaluationRun | null;
  builderOnly: EvaluationRun | null;
  open: boolean;
  onToggle: () => void;
  running: boolean;
  disabled: boolean;
  onRun: () => void;
}) {
  const meta = (multiPass ?? builderOnly)?.experiment_metadata;
  const everRun = multiPass !== null || builderOnly !== null;
  return (
    <section className="card overflow-hidden">
      <div className="flex items-center justify-between gap-4 px-5 py-3">
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={open}
          className="flex min-w-0 flex-1 items-start gap-2 rounded-md text-left"
        >
          <Chevron open={open} className="mt-0.5" />
          <span className="flex min-w-0 flex-col gap-1">
            <span className="truncate text-sm font-medium text-stone-900">{title}</span>
            <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
              <span className="meta">{scenarioId}</span>
              {everRun && !open && (
                <>
                  <ModeSummary label="Multi-pass" run={multiPass} />
                  <ModeSummary label="Builder-only" run={builderOnly} />
                </>
              )}
            </span>
          </span>
        </button>
        <button
          type="button"
          className="button-secondary h-8 shrink-0 px-3 text-xs"
          disabled={disabled}
          onClick={onRun}
        >
          {running ? "Running…" : everRun ? "Re-run" : "Run"}
        </button>
      </div>

      {open && (
        <div className="border-t border-stone-200">
          {!everRun ? (
            <p className="px-5 py-4 text-sm text-stone-500">
              Not run yet. Use <span className="font-medium text-stone-700">Run</span> to evaluate
              this scenario.
            </p>
          ) : (
            <>
              <RunTable
                variant="scenario"
                columns={[
                  { key: "multi_pass", label: "Multi-pass", run: multiPass, accent: true },
                  { key: "builder_only", label: "Builder-only", run: builderOnly },
                ]}
              />
              {meta && <Provenance meta={meta} multiPass={multiPass} builderOnly={builderOnly} />}
            </>
          )}
        </div>
      )}
    </section>
  );
}

// Collapsed-row summary: one status dot and the check count per mode.
function ModeSummary({ label, run }: { label: string; run: EvaluationRun | null }) {
  return (
    <span className="inline-flex items-center gap-2 text-xs text-stone-600">
      <StatusDot
        passed={run ? run.passed : null}
        label={run ? (run.passed ? "passing" : "failing") : "not run"}
      />
      {label}
      <span className="meta">
        {run ? (
          <Fraction value={run.checks.filter((c) => c.passed).length} total={run.checks.length} />
        ) : (
          "not run"
        )}
      </span>
    </span>
  );
}

type RunColumn = {
  key: string;
  label: string;
  run: EvaluationRun | null;
  accent?: boolean;
};

const CELL = "px-3 py-2 first:pl-5 last:pr-5";

// One lab-report table: measures as rows, runs as columns. A scenario has two
// columns (multi-pass, builder-only) and a difference column. An incident has one.
function RunTable({
  columns,
  variant,
}: {
  columns: RunColumn[];
  variant: "scenario" | "incident";
}) {
  const [explain, setExplain] = useState(false);
  const [judgeOpen, setJudgeOpen] = useState(false);

  const isScenario = variant === "scenario";
  const single = columns.length === 1;
  const a = columns[0]?.run ?? null;
  const b = columns[1]?.run ?? null;
  const pair = isScenario && a && b ? { mp: a, bo: b } : null;
  const span = 1 + columns.length + (pair ? 1 : 0);
  const dims = isScenario ? JUDGE_DIMENSIONS : REFERENCE_FREE_DIMENSIONS;
  const anyJudge = columns.some((col) => col.run?.judge_scores);
  const anyWarnings =
    isScenario &&
    columns.some((col) => col.run && Object.keys(col.run.warning_code_counts).length > 0);
  const checkNames: string[] = [];
  for (const col of columns) {
    for (const check of col.run?.checks ?? []) {
      if (!checkNames.includes(check.name)) checkNames.push(check.name);
    }
  }

  const passedCount = (run: EvaluationRun) => run.checks.filter((c) => c.passed).length;
  const findCheck = (run: EvaluationRun | null, name: string) =>
    run?.checks.find((c) => c.name === name);

  const row = (
    label: ReactNode,
    render: (run: EvaluationRun) => ReactNode,
    options: { diff?: ReactNode; missing?: ReactNode; labelClass?: string; border?: boolean } = {},
  ) => (
    <tr className={options.border === false ? undefined : "border-b border-stone-100"}>
      <th
        scope="row"
        className={`${CELL} text-left align-baseline font-normal ${options.labelClass ?? "text-sm text-stone-600"}`}
      >
        {label}
      </th>
      {columns.map((col) => (
        <td key={col.key} className={`${CELL} text-right align-baseline text-sm text-stone-900`}>
          {col.run ? render(col.run) : (options.missing ?? <Missing />)}
        </td>
      ))}
      {pair && <td className={`${CELL} text-right align-baseline`}>{options.diff}</td>}
    </tr>
  );

  const groupRow = (content: ReactNode) => (
    <tr className="border-b border-stone-100 bg-stone-50">
      <td colSpan={span} className="px-5 py-1">
        {content}
      </td>
    </tr>
  );

  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse [&_tbody:last-of-type>tr:last-child]:border-b-0">
        <thead>
          <tr className="border-b border-stone-200">
            <th scope="col" className={`${CELL} text-left`}>
              <span className="sr-only">Measure</span>
            </th>
            {columns.map((col) => (
              <th
                key={col.key}
                scope="col"
                className={`${CELL} w-36 whitespace-nowrap text-right text-xs font-medium ${
                  col.accent ? "text-ink-700" : "text-stone-600"
                }`}
              >
                <span className="inline-flex items-center gap-2">
                  {!single && (
                    <span
                      aria-hidden
                      className={`badge-dot ${col.accent ? "bg-ink-600" : "bg-stone-400"}`}
                    />
                  )}
                  {col.label}
                </span>
              </th>
            ))}
            {pair && (
              <th
                scope="col"
                className={`${CELL} w-28 whitespace-nowrap text-right text-xs font-medium text-stone-500`}
              >
                vs builder-only
              </th>
            )}
          </tr>
        </thead>

        <tbody>
          {row(
            "Result",
            (run) => (
              <span className="inline-flex items-center gap-2">
                <StatusDot passed={run.passed} />
                {run.passed ? "Passing" : "Failing"}
              </span>
            ),
            { missing: <span className="text-xs text-stone-500">Not run</span> },
          )}
          {row(
            "Checks",
            (run) => (
              <span className="font-mono text-xs tabular-nums">
                <Fraction value={passedCount(run)} total={run.checks.length} />{" "}
                <span className="font-sans">passing</span>
              </span>
            ),
            {
              diff: pair ? (
                <Delta value={passedCount(pair.mp) - passedCount(pair.bo)} digits={0} tone="higher" />
              ) : null,
            },
          )}
          {row("Citations", (run) => (
            <span className="inline-flex items-center gap-2 font-mono text-xs tabular-nums">
              <StatusDot
                passed={
                  run.citation_total === 0 ? null : run.citation_verified === run.citation_total
                }
              />
              <span>
                <Fraction value={run.citation_verified} total={run.citation_total} />
                <span className="font-sans"> verified</span>
              </span>
            </span>
          ))}
          {row(
            "Judge score",
            (run) =>
              run.judge_scores ? (
                <span className="font-mono text-xs tabular-nums">
                  <Fraction value={run.judge_scores.overall.toFixed(2)} total={5} />
                </span>
              ) : (
                <span
                  className={isScenario ? "text-xs text-stone-500" : "cursor-help text-xs text-stone-500"}
                  title={
                    isScenario
                      ? undefined
                      : "No model is configured, so the judge did not run. The checks still apply."
                  }
                >
                  not scored (no model)
                </span>
              ),
            {
              diff:
                pair?.mp.judge_scores && pair.bo.judge_scores ? (
                  <Delta
                    value={pair.mp.judge_scores.overall - pair.bo.judge_scores.overall}
                    digits={2}
                    tone="higher"
                  />
                ) : null,
            },
          )}
          {anyWarnings && (
            <>
              {row(
                "Warnings",
                (run) => <WarningCount counts={run.warning_code_counts} />,
                { border: false },
              )}
              <tr className="border-b border-stone-100">
                <td colSpan={span} className="px-5 pb-3">
                  <div className="space-y-1 text-xs leading-5 text-stone-600">
                    {columns.map((col) =>
                      col.run && Object.keys(col.run.warning_code_counts).length > 0 ? (
                        <p key={col.key}>
                          <span className="text-stone-500">{col.label}:</span>{" "}
                          <WarningCodes counts={col.run.warning_code_counts} />
                        </p>
                      ) : null,
                    )}
                  </div>
                </td>
              </tr>
            </>
          )}
        </tbody>

        {isScenario && (
          <tbody>
            {groupRow(
              <div className="flex min-h-6 items-center text-xs font-medium text-stone-600">
                Cost
              </div>,
            )}
            {/* Offline replay records call counts even when token usage is zero. */}
            {row(
              "Model calls",
              (run) => (
                <span className="font-mono text-xs tabular-nums">
                  {run.model_calls.toLocaleString("en-US")}
                </span>
              ),
              {
                diff: pair ? (
                  <Delta value={pair.mp.model_calls - pair.bo.model_calls} digits={0} tone="neutral" />
                ) : null,
              },
            )}
            {row("Tokens", (run) =>
              run.total_tokens > 0 ? (
                <span className="font-mono text-xs tabular-nums">
                  {run.total_tokens.toLocaleString("en-US")}
                </span>
              ) : (
                <span
                  className="cursor-help font-mono text-xs text-stone-500"
                  title="Offline replay makes no live model call, so no tokens are recorded."
                >
                  n/a
                </span>
              ),
            )}
            {row(
              <span
                className="cursor-help"
                title="Wall-clock time of the offline replay. It changes from run to run, so do not compare it across modes."
              >
                Replay latency
              </span>,
              (run) => (
                <span className="font-mono text-xs tabular-nums text-stone-600">
                  {run.latency_ms.toLocaleString("en-US")} ms
                </span>
              ),
            )}
          </tbody>
        )}

        {checkNames.length > 0 && (
          <tbody>
            {groupRow(
              <div className="flex min-h-6 items-center justify-between gap-4">
                <span className="text-xs font-medium text-stone-600">Check results</span>
                <button
                  type="button"
                  onClick={() => setExplain((o) => !o)}
                  aria-expanded={explain}
                  aria-label="Explain checks"
                  title="What do these checks mean?"
                  className={`-mr-1 inline-flex size-6 items-center justify-center rounded-md transition-colors hover:bg-stone-200 hover:text-stone-700 ${
                    explain ? "bg-stone-200 text-stone-700" : "text-stone-500"
                  }`}
                >
                  <InfoIcon />
                </button>
              </div>,
            )}
            {checkNames.map((name) => {
              const failing = columns.filter((col) => findCheck(col.run, name)?.passed === false);
              const showDetail = explain || failing.length > 0;
              const detailColumns = explain ? columns : failing;
              return (
                <Fragment key={name}>
                  {row(
                    name,
                    (run) => {
                      const check = findCheck(run, name);
                      if (!check) return <Missing />;
                      return (
                        <span className="inline-flex items-center gap-2 font-mono text-xs">
                          <StatusDot passed={check.passed} />
                          {check.passed ? "pass" : "fail"}
                        </span>
                      );
                    },
                    {
                      labelClass: "font-mono text-xs leading-5 text-stone-900",
                      border: !showDetail,
                    },
                  )}
                  {showDetail && (
                    <tr className="border-b border-stone-100">
                      <td colSpan={span} className="px-5 pb-3">
                        <div className="max-w-prose space-y-1 text-xs leading-5 text-stone-600">
                          {explain && <p>{CHECK_INFO[name] ?? findCheck(a ?? b, name)?.detail}</p>}
                          {detailColumns.map((col) => {
                            const check = findCheck(col.run, name);
                            if (!check) return null;
                            return (
                              <p key={col.key}>
                                <span className="text-stone-500">
                                  {single ? "This run" : col.label}:
                                </span>{" "}
                                {check.detail}
                              </p>
                            );
                          })}
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        )}

        {anyJudge && (
          <tbody>
            {groupRow(
              <div className="flex min-h-6 flex-col justify-center gap-1 py-1">
                <button
                  type="button"
                  onClick={() => setJudgeOpen((o) => !o)}
                  aria-expanded={judgeOpen}
                  className="-ml-1 inline-flex w-fit items-center gap-2 rounded-md px-1 text-xs font-medium text-stone-600 transition-colors hover:text-stone-900"
                >
                  <Chevron open={judgeOpen} />
                  Judge breakdown
                </button>
                {!isScenario && (
                  <p className="max-w-prose pl-6 text-xs text-stone-500">
                    Scored against the incident&apos;s own cited evidence, not a reference answer.
                    It measures grounding, consistency, and honesty. It does not decide whether the
                    root cause is objectively correct.
                  </p>
                )}
              </div>,
            )}
            {judgeOpen && (
              <>
                {dims.map(({ key, label }) =>
                  columns.some((col) => col.run?.judge_scores?.scores[key] !== undefined) ? (
                    <Fragment key={key}>
                      {row(label, (run) => {
                        const score = run.judge_scores?.scores[key];
                        if (score === undefined) return <Missing />;
                        return (
                          <span className="font-mono text-xs tabular-nums">
                            <Fraction value={score} total={5} />
                          </span>
                        );
                      })}
                    </Fragment>
                  ) : null,
                )}
                <Rationales columns={columns} span={span} single={single} />
              </>
            )}
          </tbody>
        )}
      </table>
    </div>
  );
}

function Rationales({
  columns,
  span,
  single,
}: {
  columns: RunColumn[];
  span: number;
  single: boolean;
}) {
  const items = columns.filter(
    (col): col is RunColumn & { run: EvaluationRun & { judge_scores: JudgeScores } } =>
      Boolean(col.run?.judge_scores?.rationale),
  );
  if (items.length === 0) return null;
  return (
    <tr>
      <td colSpan={span} className="px-5 py-3">
        <div className={`grid gap-4 ${items.length > 1 ? "lg:grid-cols-2" : ""}`}>
          {items.map((col) => (
            <div key={col.key} className="space-y-1">
              <p className="label">{single ? "Rationale" : `${col.label} rationale`}</p>
              <p className="max-w-prose border-l-2 border-stone-300 pl-3 text-xs leading-5 text-stone-600">
                {col.run.judge_scores.rationale}
              </p>
            </div>
          ))}
        </div>
      </td>
    </tr>
  );
}

// Keys match the deterministic checks returned by the backend.
const CHECK_INFO: Record<string, string> = {
  citation_integrity:
    "Every cited evidence reference resolves to its exact source lines. This is a rule-based check. The judge is never consulted for it.",
  required_outputs: "The postmortem carries its required sections: a summary, a timeline, and hypotheses.",
  timeline_ordering: "Dated timeline events are in chronological order.",
  hypothesis_multiplicity:
    "Ambiguous evidence yields multiple competing hypotheses instead of collapsing to a single apparent answer.",
  insufficient_evidence_refusal:
    "The system refuses (no confident postmortem) exactly when evidence is insufficient, and does not wrongly reject good evidence.",
  advisory_ranking_coverage:
    "Every hypothesis holds a distinct advisory rank forming a complete 1..N ordering.",
  causal_challenge_coverage:
    "Every hypothesis carries a falsification challenge. The baseline skips the falsification round, so it fails here by design.",
  alternative_consideration:
    "Each declared plausible alternative cause was generated as a hypothesis and ranked below the lead. It was considered and rejected, not ignored.",
  counterevidence_coverage:
    "The falsifier surfaced every known counterevidence item the scenario declares, cited to exact evidence lines.",
  unsupported_causal_claims:
    "The top-ranked hypothesis rests on evidence that actually supports it. An unsupported leader fails.",
  causal_refusal: "The run refuses exactly when the scenario's expectations say it should.",
  causal_role_constraints:
    "A non-refusal run produces at least one finalizable (supported or partial) failure-mechanism candidate. A refusal run produces none.",
  unacceptable_overclaims:
    "The narrative contains none of the scenario's declared 'unacceptable overclaim' phrases. This penalizes confident but shallow output.",
};

const JUDGE_DIMENSIONS: ReadonlyArray<{ key: string; label: string }> = [
  { key: "timeline_accuracy", label: "Timeline accuracy" },
  { key: "root_cause_quality", label: "Root-cause quality" },
  { key: "evidence_grounding", label: "Evidence grounding" },
  { key: "uncertainty_honesty", label: "Uncertainty honesty" },
  { key: "explanatory_coverage", label: "Explanatory coverage" },
  { key: "falsification_quality", label: "Falsification quality" },
];

function WarningCount({ counts }: { counts: Record<string, number> }) {
  const total = Object.values(counts).reduce((sum, n) => sum + n, 0);
  return (
    <span className="inline-flex items-center gap-2 font-mono text-xs tabular-nums">
      <span aria-hidden className={`badge-dot ${total > 0 ? "bg-amber-500" : "bg-stone-300"}`} />
      {total}
    </span>
  );
}

function WarningCodes({ counts }: { counts: Record<string, number> }) {
  const entries = Object.entries(counts);
  return (
    <span className="font-mono text-amber-700">
      {entries.map(([code, count], i) => (
        <Fragment key={code}>
          {i > 0 && <span className="text-stone-400">, </span>}
          {code}
          {count > 1 ? ` ×${count}` : ""}
        </Fragment>
      ))}
    </span>
  );
}

function Provenance({
  meta,
  multiPass,
  builderOnly,
}: {
  meta: EvaluationRun["experiment_metadata"];
  multiPass: EvaluationRun | null;
  builderOnly: EvaluationRun | null;
}) {
  const ref = multiPass ?? builderOnly;
  const rows: Array<[string, string | null]> = [
    ["Model provider", meta.model_provider],
    ["Retrieval strategy", meta.retrieval_strategy],
    ["Chunking strategy", meta.chunking_strategy],
    ["Pipeline version", meta.pipeline_version],
    ["Prompt version", meta.prompt_version],
    ["Verifier version", meta.verifier_version],
    ["Check suite version", ref?.check_suite_version ?? null],
    ["Judge version", ref?.judge_version ?? "n/a"],
    ["Last run", ref ? new Date(ref.created_at).toLocaleString() : null],
  ];
  return (
    <details className="group border-t border-stone-200 px-5 py-3 text-xs">
      <summary className="-ml-1 flex w-fit cursor-pointer list-none items-center gap-2 rounded-md px-1 font-medium text-stone-600 transition-colors hover:text-stone-900 [&::-webkit-details-marker]:hidden">
        <Chevron open={false} className="group-open:rotate-90" />
        Provenance
      </summary>
      <dl className="mt-3 grid grid-cols-1 gap-x-8 gap-y-1 pl-6 sm:grid-cols-2">
        {rows.map(([k, v]) =>
          v ? (
            <div key={k} className="flex justify-between gap-4">
              <dt className="text-stone-500">{k}</dt>
              <dd className="font-mono tabular-nums text-stone-600">{v}</dd>
            </div>
          ) : null,
        )}
      </dl>
    </details>
  );
}

// Renders "3 / 5". The spaces come from margin, not text, so the text content
// stays "3/5" (the e2e suite matches /\d+\/\d+ verified/).
function Fraction({ value, total }: { value: number | string; total: number | string }) {
  return (
    <>
      {value}
      <span className="mx-1 text-stone-400">/</span>
      {total}
    </>
  );
}

function Delta({
  value,
  digits,
  tone,
}: {
  value: number;
  digits: number;
  tone: "higher" | "neutral";
}) {
  const color =
    tone === "neutral" || value === 0
      ? "text-stone-600"
      : value > 0
        ? "text-emerald-700"
        : "text-red-700";
  return <span className={`font-mono text-xs tabular-nums ${color}`}>{signed(value, digits)}</span>;
}

function Missing({ label = "n/a" }: { label?: string }) {
  return <span className="font-mono text-xs text-stone-500">{label}</span>;
}

// A 6px status dot. Give it a label when no text next to it states the status.
function StatusDot({ passed, label }: { passed: boolean | null; label?: string }) {
  const tone = passed === null ? "bg-stone-300" : passed ? "bg-emerald-600" : "bg-red-600";
  return label ? (
    <span role="img" aria-label={label} className={`badge-dot ${tone}`} />
  ) : (
    <span aria-hidden className={`badge-dot ${tone}`} />
  );
}

function Chevron({ open, className = "" }: { open: boolean; className?: string }) {
  return (
    <svg
      aria-hidden
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`size-4 shrink-0 text-stone-400 transition-transform duration-150 ${
        open ? "rotate-90" : ""
      } ${className}`}
    >
      <path d="m9 18 6-6-6-6" />
    </svg>
  );
}

function InfoIcon() {
  return (
    <svg
      aria-hidden
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="size-4"
    >
      <circle cx="12" cy="12" r="10" />
      <path d="M12 16v-4" />
      <path d="M12 8h.01" />
    </svg>
  );
}

function signed(value: number, digits: number): string {
  const fixed = value.toFixed(digits);
  return value > 0 ? `+${fixed}` : fixed;
}
