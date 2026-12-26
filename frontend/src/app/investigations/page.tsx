"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { api, type InvestigationSummary } from "@/lib/api";
import {
  formatCategory,
  formatDuration,
  formatSaved,
  LoadError,
  StatusTag,
} from "./_components/shared";

const ROW_COLUMNS = "xl:grid-cols-[200px_minmax(0,1fr)_104px_88px_152px] xl:gap-x-4";

export default function InvestigationsPage() {
  const { data, error, refetch } = useQuery({
    queryKey: ["investigations"],
    queryFn: api.listInvestigations,
  });

  return (
    <div className="space-y-8">
      <header>
        <h1 className="page-title">Investigations</h1>
        <p className="mt-2 max-w-prose text-sm text-stone-600">
          In an Investigation, a model reads the evidence of one incident with tools and looks for
          the cause. Open one to follow it step by step.
        </p>
      </header>

      {!data && !error && <p className="text-sm text-stone-500">Loading investigations…</p>}

      {error && (
        <LoadError
          title="The investigations did not load"
          error={error}
          onRetry={() => void refetch()}
        />
      )}

      {data && data.unreadable.length > 0 && (
        <p className="flex items-baseline gap-2 text-sm text-stone-600">
          <span aria-hidden className="badge-dot bg-amber-500" />
          <span>
            Not a valid Trajectory file:{" "}
            <span className="font-mono text-xs">{data.unreadable.join(", ")}</span>
          </span>
        </p>
      )}

      {data?.investigations.length === 0 && (
        <div className="card-padded text-sm">
          <p className="font-medium text-stone-900">No investigations yet</p>
          <p className="mt-1 text-stone-600">
            An Investigation appears here after{" "}
            <code className="font-mono text-xs">python -m postmortem.investigation run</code> saves
            it.
          </p>
        </div>
      )}

      {data && data.investigations.length > 0 && (
        <div className="card overflow-hidden">
          <div
            aria-hidden
            className={`hidden h-9 items-center border-b border-stone-200 bg-stone-50 px-5 text-xs text-stone-500 xl:grid ${ROW_COLUMNS}`}
          >
            <span>Investigation</span>
            <span>Result</span>
            <span>Status</span>
            <span className="text-right">Time taken</span>
            <span className="text-right">Saved</span>
          </div>
          <ul className="divide-y divide-stone-200">
            {data.investigations.map((item) => (
              <Row key={item.id} item={item} />
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function Row({ item }: { item: InvestigationSummary }) {
  return (
    <li
      className={`flex flex-col gap-2 px-5 py-4 transition-colors hover:bg-stone-50 xl:grid xl:items-center ${ROW_COLUMNS}`}
    >
      <Link
        href={`/investigations/${encodeURIComponent(item.id)}`}
        className="link break-words font-mono text-sm"
      >
        {item.id}
      </Link>
      <div className="min-w-0 text-sm text-stone-600">
        {item.status === "concluded" ? (
          <>
            <p className="text-stone-900">
              {item.result.component}: {formatCategory(item.result.fault_category)}
            </p>
            <p className="line-clamp-2">{item.result.statement}</p>
          </>
        ) : (
          <p>{item.result.reason}</p>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 xl:contents">
        <StatusTag status={item.status} />
        <span className="meta xl:text-right">{formatDuration(item.duration_s)}</span>
        <time dateTime={item.saved_at} className="meta xl:text-right">
          {formatSaved(item.saved_at)}
        </time>
      </div>
    </li>
  );
}
