import Link from "next/link";

// The product moment: a line-numbered printout with the one cited line marked in ink,
// and the postmortem claim that cites it.
const LOG_LINES = [
  { time: "14:28", text: "deploy v184 started" },
  { time: "14:31", text: "rolling restart of api-* pods" },
  { time: "14:32", text: "500s spike to 12% of req" },
  { time: "14:34", text: "rollback initiated" },
  { time: "14:37", text: "error rate back to baseline" },
];

const CITED_LINE = 3;

const STEPS = [
  { n: "01", title: "Capture", body: "Record the incident with a severity and a short summary" },
  { n: "02", title: "Attach", body: "Add logs, notes and traces. Each line gets a permanent address" },
  { n: "03", title: "Cite", body: "Draft the postmortem with every claim tied to its source lines" },
];

export default function Home() {
  return (
    <div className="xl:pt-6">
      <div className="grid gap-12 xl:grid-cols-[minmax(0,5fr)_minmax(0,6fr)] xl:items-center xl:gap-16">
        <div>
          <h1 className="font-display text-[40px] font-normal leading-[1.06] tracking-[-0.02em] text-stone-900 sm:text-[52px]">
            Postmortems that cite the log line behind every claim
          </h1>
          <p className="mt-6 max-w-[36rem] text-lg leading-7 text-stone-600">
            For on-call engineers writing up an incident. Capture it, attach line-addressable
            logs and notes, and the agent drafts a postmortem where each claim links to its
            source line.
          </p>
          <div className="mt-8 flex flex-wrap items-center gap-3">
            <Link href="/incidents" className="button-primary h-11 px-5">
              View incidents
            </Link>
            <Link href="/incidents/new" className="button-secondary h-11 px-5">
              New incident
            </Link>
          </div>
        </div>

        <figure className="card overflow-hidden">
          <div className="flex h-10 items-center justify-between border-b border-stone-200 px-4">
            <span className="meta">api-errors.log</span>
            <span className="meta">{LOG_LINES.length} lines</span>
          </div>
          <ol className="scroll-area overflow-x-auto py-2 font-mono text-sm leading-7">
            {LOG_LINES.map((line, idx) => {
              const number = idx + 1;
              const cited = number === CITED_LINE;
              return (
                <li key={number} className="grid min-w-max grid-cols-[48px_minmax(0,1fr)]">
                  <span
                    className={`select-none border-r border-stone-200 bg-stone-50 pr-3 text-right text-xs leading-7 tabular-nums ${
                      cited ? "font-medium text-ink-700" : "text-stone-400"
                    }`}
                  >
                    {number}
                  </span>
                  <span
                    className={`flex gap-4 whitespace-nowrap pl-4 pr-6 ${
                      cited ? "line-cited text-stone-900" : "text-stone-700"
                    }`}
                  >
                    <span className="tabular-nums text-stone-400">{line.time}</span>
                    <span>{line.text}</span>
                  </span>
                </li>
              );
            })}
          </ol>
          <figcaption className="border-t border-stone-200 bg-stone-50 px-5 py-4">
            <p className="label">From the postmortem</p>
            <p className="mt-2 text-sm leading-6 text-stone-800">
              At 14:32, 500 errors spiked to 12% of API requests{" "}
              <span className="cite">L{CITED_LINE}</span>
            </p>
          </figcaption>
        </figure>
      </div>

      <ol className="mt-16 grid divide-y divide-stone-200 border-t border-stone-200 sm:grid-cols-3 sm:divide-x sm:divide-y-0">
        {STEPS.map((step) => (
          <li key={step.n} className="py-5 sm:px-6 sm:first:pl-0 sm:last:pr-0">
            <span className="meta">{step.n}</span>
            <h2 className="mt-2 text-sm font-medium text-stone-900">{step.title}</h2>
            <p className="mt-1 text-sm leading-6 text-stone-600">{step.body}</p>
          </li>
        ))}
      </ol>
    </div>
  );
}
