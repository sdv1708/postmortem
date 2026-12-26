"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

// Line icons: one set, 16px, stroke 1.5, text-role color.
function IconIncidents() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
      <path d="M14 3v5h5" />
      <path d="M9 13h6" />
      <path d="M9 17h4" />
    </svg>
  );
}

function IconInvestigations() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <circle cx="11" cy="11" r="6" />
      <path d="m20 20-4.8-4.8" />
    </svg>
  );
}

function IconEvaluations() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M4 19h16" />
      <path d="M7 15V9" />
      <path d="M12 15V5" />
      <path d="M17 15v-3" />
    </svg>
  );
}

const ITEMS = [
  { href: "/incidents", label: "Incidents", icon: IconIncidents },
  { href: "/investigations", label: "Investigations", icon: IconInvestigations },
  { href: "/evaluations", label: "Evaluations", icon: IconEvaluations },
];

export function AppNav({ orientation }: { orientation: "vertical" | "horizontal" }) {
  const pathname = usePathname() ?? "/";
  const vertical = orientation === "vertical";
  return (
    <nav aria-label="Primary" className={vertical ? "flex flex-col gap-0.5" : "flex items-center gap-1"}>
      {ITEMS.map(({ href, label, icon: Icon }) => {
        const active = pathname === href || pathname.startsWith(`${href}/`);
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? "page" : undefined}
            className={`flex h-8 items-center gap-2.5 rounded-lg px-2.5 text-sm transition-colors ${
              active
                ? "bg-white font-medium text-stone-900 shadow-[0_0_0_1px_rgba(28,25,23,0.08),0_1px_2px_rgba(28,25,23,0.04)]"
                : "text-stone-600 hover:bg-stone-200/50 hover:text-stone-900"
            }`}
          >
            <span className={active ? "text-ink-600" : "text-stone-400"}>
              <Icon />
            </span>
            {/* On narrow top bars show the icon only. The text stays as the link name. */}
            <span className={vertical ? undefined : "max-sm:sr-only"}>{label}</span>
          </Link>
        );
      })}
    </nav>
  );
}

/** The mark: three log lines, the middle one cited in ink. */
export function BrandMark() {
  return (
    <svg width="20" height="20" viewBox="0 0 20 20" fill="none" strokeWidth="1.75" strokeLinecap="round" aria-hidden>
      <path d="M3 4.5h10" stroke="#a8a29e" />
      <path d="M3 10h14" stroke="#2f4ea3" />
      <path d="M3 15.5h7" stroke="#a8a29e" />
    </svg>
  );
}
