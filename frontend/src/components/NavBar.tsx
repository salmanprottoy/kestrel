"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { BackendStatus } from "@/components/BackendStatus";
import { DEV_LINKS } from "@/lib/config";

const NAV_ITEMS = [
  { href: "/", label: "Playground" },
  { href: "/evals", label: "Evals" },
  { href: "/traces", label: "Traces" },
] as const;

export function NavBar() {
  const pathname = usePathname();

  return (
    <header className="sticky top-0 z-20 border-b border-[var(--border)] bg-[var(--surface)]/95 backdrop-blur-xs">
      <div className="mx-auto flex h-14 max-w-5xl items-center justify-between gap-3 px-4 sm:gap-4 sm:px-6">
        <div className="flex min-w-0 items-center gap-4 sm:gap-6">
          <Link
            href="/"
            className="inline-flex shrink-0 items-center gap-2 text-[var(--ink-strong)]"
            aria-label="Kestrel home"
          >
            <svg
              width="18"
              height="18"
              viewBox="0 0 18 18"
              fill="none"
              aria-hidden="true"
              className="shrink-0"
            >
              <rect
                x="1"
                y="1"
                width="16"
                height="16"
                rx="3.5"
                stroke="#2F3437"
                strokeWidth="1.4"
              />
              <path
                d="M5.5 12.2L9 5.5L12.5 12.2M6.8 10.2H11.2"
                stroke="#2F3437"
                strokeWidth="1.35"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
            <span className="text-[15px] font-semibold tracking-[-0.02em]">
              Kestrel
            </span>
          </Link>

          <nav aria-label="Primary" className="flex items-center gap-0.5 sm:gap-1">
            {NAV_ITEMS.map((item) => {
              const isActive =
                item.href === "/"
                  ? pathname === "/"
                  : pathname.startsWith(item.href);

              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={isActive ? "page" : undefined}
                  className={`relative rounded-md px-2.5 py-1.5 text-[13px] transition-colors ${
                    isActive
                      ? "bg-[var(--canvas)] font-medium text-[var(--ink-strong)]"
                      : "text-[var(--ink-muted)] hover:bg-[var(--surface-muted)] hover:text-[var(--ink-strong)]"
                  }`}
                >
                  {item.label}
                  {isActive ? (
                    <span
                      aria-hidden="true"
                      className="absolute right-2.5 -bottom-[11px] left-2.5 h-[2px] bg-[var(--ink-strong)]"
                    />
                  ) : null}
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="flex shrink-0 items-center gap-3 sm:gap-4">
          <div className="hidden items-center gap-3 text-[12px] text-[var(--ink-muted)] md:flex">
            <a
              href={DEV_LINKS.jaeger}
              target="_blank"
              rel="noopener noreferrer"
              className="transition-colors hover:text-[var(--ink-strong)]"
            >
              Jaeger ↗
            </a>
            <a
              href={DEV_LINKS.grafana}
              target="_blank"
              rel="noopener noreferrer"
              className="transition-colors hover:text-[var(--ink-strong)]"
            >
              Grafana ↗
            </a>
          </div>
          <BackendStatus />
        </div>
      </div>
    </header>
  );
}
