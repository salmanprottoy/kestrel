import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { NavBar } from "@/components/NavBar";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Kestrel — Eval-First Agentic RAG & MCP Console",
  description:
    "Self-hostable evaluation-first agentic RAG and Model Context Protocol console backed by PostgreSQL pgvector halfvec hybrid RRF and OpenTelemetry GenAI.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body
        className={`${geistSans.variable} ${geistMono.variable} flex min-h-screen flex-col bg-[var(--canvas)] text-[var(--ink)] antialiased`}
      >
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-md focus:border focus:border-[var(--border-strong)] focus:bg-[var(--surface)] focus:px-3 focus:py-1.5 focus:text-[13px] focus:font-medium focus:text-[var(--ink-strong)]"
        >
          Skip to main content
        </a>
        <NavBar />
        <main
          id="main-content"
          className="mx-auto w-full max-w-5xl flex-1 px-4 py-8 sm:px-6 sm:py-11"
        >
          {children}
        </main>
        <footer className="border-t border-[var(--border)] bg-[var(--surface)]/70">
          <div className="mx-auto flex max-w-5xl flex-col gap-2 px-4 py-5 text-[12px] text-[var(--ink-muted)] sm:flex-row sm:items-center sm:justify-between sm:px-6">
            <span>Kestrel v0.1.0 · Apache-2.0 · Eval-First Agentic RAG &amp; MCP</span>
            <span className="font-mono text-[11px] tabular-nums">
              PostgreSQL 17 · pgvector halfvec(1536) · FastMCP · OTel GenAI
            </span>
          </div>
        </footer>
      </body>
    </html>
  );
}
