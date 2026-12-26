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
        <NavBar />
        <main className="mx-auto w-full max-w-5xl flex-1 px-5 py-10 sm:px-6 sm:py-12">
          {children}
        </main>
        <footer className="border-t border-[var(--border)] bg-[var(--surface)]/60">
          <div className="mx-auto flex max-w-5xl flex-col gap-2 px-5 py-5 text-[12px] text-[var(--ink-muted)] sm:flex-row sm:items-center sm:justify-between sm:px-6">
            <span>Kestrel v0.1.0 · Apache-2.0 · Milestone M0 Bootstrap</span>
            <span className="font-mono text-[11px]">
              PostgreSQL 17 · pgvector halfvec(1536) · FastMCP · OTel GenAI
            </span>
          </div>
        </footer>
      </body>
    </html>
  );
}
