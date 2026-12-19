import type { ReactNode } from "react";

export const GLOSSARY = {
  advisoryRank:
    "The agent's plausibility order, set after it challenged every hypothesis. It guides your review. It is not a probability, and it is not the confirmed root cause until a human decides.",
  generatedOrder:
    "Where this sat when the agent first drafted the list, before challenges re-ordered it. Shown so you can see where the ranking changed.",
  whyThisRank:
    "The five things the agent weighed to place this hypothesis here. The ranking guides your attention; it never replaces your judgment.",
  supported:
    "Every major claim here is backed by a verified citation to your evidence.",
  partial:
    "Some claims are backed by evidence, but at least one is only partly supported. Read the caution note before relying on it.",
  unsupported:
    "At least one major claim has no verified citation. It stays visible for audit, but do not treat it as established fact.",
  assumption:
    "Stated without a supporting citation. Treat it as an assumption to check, not a verified fact.",
  reviewProposed:
    "No decision yet. Use Accept or Reject to record your decision.",
  reviewAccepted: "You marked this hypothesis as accepted.",
  reviewRejected: "You marked this hypothesis as rejected.",
  proposedAlternative:
    "The agent's own hypotheses missed this, so its falsifier raised it as an alternative, then challenged and ranked it like any other. Not a root cause.",
  leadingChallenged:
    "Ranked first by plausibility, but an unresolved critical challenge means it cannot be presented as the root cause without an explicit human override.",
  challengeCritical:
    "The agent found evidence serious enough that this cannot be called the root cause without an explicit human override.",
  challengeMaterial:
    "The agent found evidence that weakens this hypothesis or limits its role. Worth weighing, but not disqualifying.",
  challengeMinor:
    "The agent raised a small caveat that only slightly weakens this hypothesis.",
  falsification:
    "The agent's attempt to disprove its own hypothesis: a built-in stress test, not a verdict against it.",
  counterclaims:
    "Specific, cited points that argue against this hypothesis.",
  evidenceGaps:
    "What is missing from the evidence that would confirm or rule this out.",
  falsificationTests:
    "Concrete checks you could run to prove or disprove this.",
  remediation:
    "Fixes the agent drafted for this cause. They are proposals. Accept or reject them in the remediation panel.",
  unknowns: "Open questions the agent could not answer from the evidence.",
  validationSteps: "How to confirm this hypothesis before you act on it.",
} as const;

// The focusable wrapper exposes the same help to keyboard users.
export function Tip({
  text,
  children,
  className = "",
}: {
  text: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span className={`group/tip relative inline-flex ${className}`} tabIndex={0}>
      {children}
      <span
        role="tooltip"
        className="pointer-events-none absolute bottom-full left-1/2 z-50 mb-2 w-max max-w-[16rem] -translate-x-1/2 translate-y-1 rounded-lg bg-stone-900 px-3 py-2 text-xs font-normal normal-case leading-5 tracking-normal text-stone-50 opacity-0 shadow-[0_1px_2px_rgba(28,25,23,0.04)] transition-[opacity,transform] duration-150 group-hover/tip:translate-y-0 group-hover/tip:opacity-100 group-focus-within/tip:translate-y-0 group-focus-within/tip:opacity-100 motion-reduce:transition-none"
      >
        {text}
      </span>
    </span>
  );
}

// Help trigger: a 16px circle-help line icon (lucide), stroke 1.5, muted text role.
export function InfoTip({ text, className = "" }: { text: string; className?: string }) {
  return (
    <Tip text={text}>
      <span
        role="img"
        aria-label={text}
        className={`inline-flex h-4 w-4 shrink-0 cursor-help items-center justify-center text-stone-400 transition-colors hover:text-stone-600 ${className}`}
      >
        <svg
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden
        >
          <circle cx="12" cy="12" r="9" />
          <path d="M9.5 9.25a2.5 2.5 0 0 1 4.86.83c0 1.67-2.36 2.17-2.36 3.42" />
          <path d="M12 16.75h.01" />
        </svg>
      </span>
    </Tip>
  );
}
