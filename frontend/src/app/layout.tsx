import type { Metadata } from "next";
import Link from "next/link";
import { IBM_Plex_Mono, IBM_Plex_Sans, Newsreader } from "next/font/google";
import "./globals.css";
import { Providers } from "./providers";
import { AppNav, BrandMark } from "./_components/AppNav";

const sans = IBM_Plex_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  display: "swap",
  variable: "--font-sans",
});

const mono = IBM_Plex_Mono({
  subsets: ["latin"],
  weight: ["400", "500"],
  display: "swap",
  variable: "--font-mono",
});

const display = Newsreader({
  subsets: ["latin"],
  weight: ["400", "500"],
  display: "swap",
  variable: "--font-display",
});

export const metadata: Metadata = {
  title: "Postmortem Agent",
  description: "Postmortems where every claim cites the evidence line that supports it",
};

function Wordmark() {
  return (
    <Link href="/" className="flex items-center gap-2.5 rounded-md">
      <BrandMark />
      <span className="whitespace-nowrap text-[15px] font-medium leading-none text-stone-900">Postmortem Agent</span>
    </Link>
  );
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${sans.variable} ${mono.variable} ${display.variable}`}>
      <body>
        <Providers>
          <div className="min-h-screen lg:grid lg:grid-cols-[248px_minmax(0,1fr)]">
            <aside className="hidden border-r border-stone-200 bg-[#f1f0ec] lg:block">
              <div className="sticky top-0 flex h-screen flex-col px-4 py-5">
                <div className="px-1.5">
                  <Wordmark />
                </div>
                <div className="mt-8">
                  <p className="px-2.5 pb-2 text-xs text-stone-500">Workspace</p>
                  <AppNav orientation="vertical" />
                </div>
                <div className="mt-auto px-2.5 text-xs leading-5 text-stone-500">
                  Every claim cites the evidence line that supports it
                </div>
              </div>
            </aside>

            <div className="flex min-w-0 flex-col">
              <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-4 border-b border-stone-200 bg-[#f7f6f3]/90 px-5 backdrop-blur lg:hidden">
                <Wordmark />
                <AppNav orientation="horizontal" />
              </header>
              <main className="w-full max-w-[1240px] flex-1 px-5 py-8 sm:px-8 lg:px-10 lg:py-10">
                {children}
              </main>
            </div>
          </div>
        </Providers>
      </body>
    </html>
  );
}
