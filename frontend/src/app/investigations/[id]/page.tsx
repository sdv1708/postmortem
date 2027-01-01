"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import {
  api,
  type CausalChain,
  type CitedLine,
  type Finding,
  type Investigation,
  type InvestigationStep,
} from "@/lib/api";
import {
  formatCategory,
  formatDuration,
  formatSaved,
  LoadError,
  StatusTag,
} from "../_components/shared";

const FOLDED_LINES = 12;
const FOLDED_CHARS = 2000;

export default function InvestigationPage() {
  const id = decodeURIComponent(useParams<{ id: string }>().id);
  const { data, error, refetch } = useQuery({
    queryKey: ["investigations", id],
    queryFn: () => api.getInvestigation(id),
  });

  return (
    <div className="space-y-10">
      <header className="space-y-3">
        <Link href="/investigations" className="link text-sm">
          All investigations
        </Link>
        <h1 className="page-title break-words">{id}</h1>
        {data && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <StatusTag status={data.status} />
            <span className="meta">
              Saved <time dateTime={data.saved_at}>{formatSaved(data.saved_at)}</time>
            </span>
          </div>
        )}
      </header>

      {!data && !error && <p className="text-sm text-stone-500">Loading the investigation…</p>}
      {error && (
        <LoadError
          title="The investigation did not load"
          error={error}
          onRetry={() => void refetch()}
        />
      )}
      {data && (
        <>
          <Totals investigation={data} />
          <Result investigation={data} />
          {data.findings.length > 0 && <Findings findings={data.findings} />}
          <Steps steps={data.steps} />
        </>
      )}
    </div>
  );
}

function Totals({ investigation }: { investigation: Investigation }) {
  const { step_count, tool_call_count, duration_s, limits } = investigation;
  const totals = [
    { label: "Steps", value: step_count },
    { label: "Tool calls", value: tool_call_count, limit: limits.tool_calls },
    { label: "Time taken", value: formatDuration(duration_s), limit: formatDuration(limits.seconds) },
  ];
  return (
    <section aria-label="Totals">
      <dl className="flex flex-wrap gap-x-12 gap-y-4 border-y border-stone-200 py-4">
        {totals.map(({ label, value, limit }) => (
          <div key={label}>
            <dt className="label">{label}</dt>
            <dd className="font-mono text-base tabular-nums text-stone-900">
              {value}
              {limit && <span className="text-stone-500"> / {limit}</span>}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function Result({ investigation }: { investigation: Investigation }) {
  return (
    <section aria-labelledby="result" className="space-y-3">
      <h2 id="result" className="section-title">
        Result
      </h2>
      <div className="card-padded space-y-5">
        {investigation.status === "inconclusive" && (
          <div>
            <p className="label">Inconclusive Investigation: it names no cause</p>
            <p className="mt-1 text-stone-900">{investigation.result.reason}</p>
          </div>
        )}
        {investigation.status === "failed" && (
          <div>
            <p className="label">
              Failed Investigation: an error stopped it, so it says nothing about the cause
            </p>
            <p className="mt-1 text-stone-900 [overflow-wrap:anywhere]">
              {investigation.result.reason}
            </p>
            <p className="mt-2 font-mono text-xs text-red-700">{investigation.result.code}</p>
          </div>
        )}
        {investigation.status === "concluded" && (
          <>
            <div>
              <p className="label">RCA Hypothesis: a possible cause for a person to review</p>
              <p className="mt-1 max-w-prose text-stone-900">{investigation.result.statement}</p>
            </div>
            <dl className="grid gap-x-8 gap-y-4 sm:grid-cols-3">
              <Field label="Component">{investigation.result.component}</Field>
              <Field label="Fault category">
                {formatCategory(investigation.result.fault_category)}
              </Field>
              <Field label="Onset time">
                <time className="font-mono tabular-nums">{investigation.result.onset_time}</time>
              </Field>
              <div className="sm:col-span-3">
                <Field label="Cited lines (source and line number)">
                  <CitedLines lines={investigation.result.cited_lines} />
                </Field>
              </div>
            </dl>
            {investigation.result.causal_chain && (
              <Chain chain={investigation.result.causal_chain} />
            )}
          </>
        )}
      </div>
    </section>
  );
}

function Chain({ chain }: { chain: CausalChain }) {
  const parts = [
    { role: "Failure mechanism", ...chain.mechanism },
    ...(chain.trigger ? [{ role: "Trigger", ...chain.trigger }] : []),
    ...chain.amplifying_conditions.map((factor) => ({ role: "Amplifying condition", ...factor })),
    { role: "Symptoms", statement: null, findings: chain.symptoms },
  ];
  return (
    <dl aria-label="Causal chain" className="space-y-4 border-t border-stone-200 pt-5">
      {parts.map(({ role, statement, findings }, index) => (
        <Field key={index} label={role}>
          {statement && <span className="mr-2">{statement}</span>}
          <span className="inline-flex flex-wrap gap-2 align-middle">
            {findings.map((id, position) => (
              <a key={position} href={`#finding-${id}`} className="cite hover:border-ink-700">
                {id}
              </a>
            ))}
          </span>
        </Field>
      ))}
      {chain.late_cause && (
        <Field label="Order not supported">
          No cited line with a comparable time shows the cause before the first symptom. Check if
          this cause is correct.
        </Field>
      )}
    </dl>
  );
}

function CitedLines({ lines }: { lines: CitedLine[] }) {
  return (
    <span className="flex flex-wrap gap-2">
      {lines.map(({ source, line }, index) => (
        <span key={index} className="cite h-auto min-h-[18px] break-all">
          {source}:{line}
        </span>
      ))}
    </span>
  );
}

function Findings({ findings }: { findings: Finding[] }) {
  return (
    <section aria-labelledby="findings" className="space-y-3">
      <div>
        <h2 id="findings" className="section-title">
          Findings
        </h2>
        <p className="mt-1 max-w-prose text-sm text-stone-600">
          Observations that the model recorded. Code checked that each cited line exists, and that
          the times agree with the lines. No check reads the statement.
        </p>
      </div>
      {/* overflow-hidden would cancel the scroll margin of the first Finding. */}
      <ol className="card divide-y divide-stone-200 overflow-clip">
        {findings.map(({ id, statement, start, end, cited_lines }) => (
          <li
            key={id}
            id={`finding-${id}`}
            className="scroll-mt-20 space-y-2 px-5 py-4 transition-colors target:bg-ink-50"
          >
            <h3 className="break-all font-mono text-sm font-medium text-stone-900">{id}</h3>
            <p className="max-w-prose break-words text-sm text-stone-900">{statement}</p>
            <p className="meta">{start ? `${start} to ${end}` : "The cited lines have no time"}</p>
            <CitedLines lines={cited_lines} />
          </li>
        ))}
      </ol>
    </section>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="label">{label}</dt>
      <dd className="mt-1 break-words text-sm text-stone-900">{children}</dd>
    </div>
  );
}

function Steps({ steps }: { steps: InvestigationStep[] }) {
  return (
    <section aria-labelledby="steps" className="space-y-3">
      <div>
        <h2 id="steps" className="section-title">
          Steps
        </h2>
        <p className="mt-1 max-w-prose text-sm text-stone-600">
          In each Step, the model says what it does next and calls tools. Open a Step to see the
          input and the output of each call.
        </p>
      </div>
      <ol className="card divide-y divide-stone-200 overflow-hidden">
        {steps.map((step, index) => (
          <StepItem
            key={index}
            number={index + 1}
            step={step}
            startedS={steps[index - 1]?.times_s.at(-1) ?? 0}
          />
        ))}
      </ol>
    </section>
  );
}

function StepItem({
  number,
  step: { turn, results, times_s },
  startedS,
}: {
  number: number;
  step: InvestigationStep;
  startedS: number;
}) {
  const failedAttempts = turn.model_calls.filter((call) => call.error_code);
  const noTurn = failedAttempts.length > 0 && failedAttempts.length === turn.model_calls.length;
  return (
    <li>
      <details className="group">
        <summary className="grid cursor-pointer list-none grid-cols-[16px_minmax(0,1fr)_auto] gap-x-3 px-5 py-4 transition-colors hover:bg-stone-50 [&::-webkit-details-marker]:hidden">
          <Chevron />
          <div className="min-w-0 space-y-1">
            <h3 className="text-sm font-medium text-stone-900">Step {number}</h3>
            {turn.text && (
              <p className="line-clamp-2 whitespace-pre-wrap break-words text-sm text-stone-600 group-open:line-clamp-none">
                {turn.text}
              </p>
            )}
            <p className="flex flex-wrap gap-x-4 font-mono text-xs text-stone-500 group-open:hidden">
              {turn.tool_calls.map((call, index) => (
                <span key={index} className="break-all">
                  {call.name}
                  {results[index]?.is_error && <span className="text-red-700"> rejected</span>}
                </span>
              ))}
              {failedAttempts.length > 0 && (
                <span className="text-red-700">
                  {failedAttempts.length} failed attempt{failedAttempts.length === 1 ? "" : "s"}
                </span>
              )}
            </p>
          </div>
          <span className="meta">{formatDuration(times_s.at(-1)! - startedS)}</span>
        </summary>
        <div className="space-y-6 px-5 pb-5 pl-12">
          {failedAttempts.length > 0 && (
            <div>
              <p className="label text-red-700">Failed attempts to call the model</p>
              <ul className="mt-1 space-y-1 font-mono text-xs text-stone-900">
                {failedAttempts.map((call) => (
                  <li key={call.attempt} className="[overflow-wrap:anywhere]">
                    {call.attempt}. {call.error_code}: {call.error_message}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {turn.tool_calls.length === 0 && (
            <p className="text-sm text-stone-500">
              {noTurn ? "The model gave no turn" : "This Step has no tool call"}
            </p>
          )}
          {turn.tool_calls.map((call, index) => {
            const result = results[index];
            return (
              <div key={index} className="space-y-3">
                <h4 className="break-all font-mono text-sm text-stone-900">{call.name}</h4>
                <FoldedText label="Input" text={inputText(call.input)} />
                {result ? (
                  <FoldedText
                    label={result.is_error ? "Rejected" : "Output"}
                    text={outputText(result.text)}
                    isError={result.is_error}
                  />
                ) : (
                  <p className="text-sm text-stone-500">
                    Not run: the Investigation ended before this call
                  </p>
                )}
              </div>
            );
          })}
        </div>
      </details>
    </li>
  );
}

function FoldedText({ label, text, isError }: { label: string; text: string; isError?: boolean }) {
  const [open, setOpen] = useState(false);
  const lines = text.split("\n");
  const folded = lines.slice(0, FOLDED_LINES).join("\n").slice(0, FOLDED_CHARS);
  return (
    <div>
      <p className={`label ${isError ? "text-red-700" : ""}`}>{label}</p>
      <pre className="mt-1 whitespace-pre-wrap rounded-lg border border-stone-200 bg-stone-50 p-3 font-mono text-xs leading-5 text-stone-900 [overflow-wrap:anywhere]">
        {open ? text : folded}
      </pre>
      {folded.length < text.length && (
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="link mt-2 text-xs"
        >
          {open
            ? "Show less"
            : `Show full ${label.toLowerCase()} (${lines.length} line${lines.length === 1 ? "" : "s"})`}
        </button>
      )}
    </div>
  );
}

function inputText(input: Record<string, unknown> | string): string {
  if (typeof input === "string") return input;
  return Object.entries(input)
    .map(([key, value]) => `${key}: ${typeof value === "string" ? value : JSON.stringify(value)}`)
    .join("\n");
}

// The tags mark log data for the model. The tools escape them in log text, so no log line is lost.
function outputText(text: string): string {
  return text
    .split("\n")
    .filter((line) => line !== "<evidence>" && line !== "</evidence>")
    .join("\n");
}

function Chevron() {
  return (
    <svg
      className="mt-0.5 text-stone-400 transition-transform group-open:rotate-90"
      width="16" height="16" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"
      aria-hidden
    >
      <path d="m9 18 6-6-6-6" />
    </svg>
  );
}
