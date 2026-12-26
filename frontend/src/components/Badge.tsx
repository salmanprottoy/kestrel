import type { ReactNode } from "react";

export type BadgeTone = "green" | "red" | "blue" | "yellow" | "neutral";

const TONE_CLASSES: Record<BadgeTone, string> = {
  green:
    "border-[var(--pastel-green-border)] bg-[var(--pastel-green-bg)] text-[var(--pastel-green-ink)]",
  red: "border-[var(--pastel-red-border)] bg-[var(--pastel-red-bg)] text-[var(--pastel-red-ink)]",
  blue: "border-[var(--pastel-blue-border)] bg-[var(--pastel-blue-bg)] text-[var(--pastel-blue-ink)]",
  yellow:
    "border-[var(--pastel-yellow-border)] bg-[var(--pastel-yellow-bg)] text-[var(--pastel-yellow-ink)]",
  neutral:
    "border-[var(--border)] bg-[var(--canvas)] text-[var(--ink-muted)]",
};

export function Badge({
  tone = "neutral",
  children,
  className = "",
  dot = false,
}: {
  tone?: BadgeTone;
  children: ReactNode;
  className?: string;
  dot?: boolean;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[10.5px] font-medium uppercase tracking-[0.04em] whitespace-nowrap ${TONE_CLASSES[tone]} ${className}`}
    >
      {dot ? (
        <span
          aria-hidden="true"
          className="h-1.5 w-1.5 rounded-full bg-current"
        />
      ) : null}
      {children}
    </span>
  );
}
