import type { BulkRow } from "../types";

export const STAGE_LABEL: Record<string, string> = {
  parse: "bad config",
  config: "invalid",
  start: "failed",
  connect: "unreachable",
  request: "failed",
  done: "working",
  input: "invalid",
  busy: "busy",
  setup: "setup",
  error: "offline",
};

// Longest a test may take before the browser gives up: the server caps a
// single run well below this, so exceeding it means the request was lost.
export const REQUEST_TIMEOUT_MS = 90000;
export const BULK_TIMEOUT_MS = 600000;
export const SUBSCRIPTION_TIMEOUT_MS = 25000;

export function ms(value: number | null | undefined): string {
  return value == null ? "-" : Math.round(value * 1000) + " ms";
}

export function kib(value: number | null | undefined): string {
  if (value == null) return "-";
  if (value < 1024) return value + " B";
  return (value / 1024).toFixed(1) + " KB";
}

// Subscriptions have no visible URI scheme until the server decodes them.
export function countLinks(text: string): number {
  const matches = String(text).match(/[a-z0-9+.-]+:\/\/[^\s"']+/gi);
  return matches ? matches.length : 0;
}

export function isFileProtocol(): boolean {
  return window.location.protocol === "file:";
}

export function connectionHelp(error: unknown): string {
  if (isFileProtocol()) {
    return (
      "This page was opened as a file, so it cannot reach the server. " +
      "Run 'python3 server.py' in the project folder, then open " +
      "http://127.0.0.1:8000 instead of double-clicking index.html."
    );
  }
  const message = error instanceof Error ? error.message : "";
  const aborted =
    (error instanceof Error && error.name === "AbortError") ||
    /abort|timeout/i.test(message);
  if (aborted) {
    return (
      "The request took longer than " +
      REQUEST_TIMEOUT_MS / 1000 +
      "s and was cancelled. The server may have stopped mid-test - " +
      "check the terminal running it."
    );
  }
  if (/Failed to fetch|NetworkError|load failed/i.test(message)) {
    return (
      "No response from " +
      location.host +
      ". The server is probably not " +
      "running - start it with 'python3 server.py', or restart it if it just crashed."
    );
  }
  return "Could not reach the server: " + (message || "unknown error");
}

export function compareRows(a: BulkRow, b: BulkRow): number {
  if (a.ok !== b.ok) return a.ok ? -1 : 1;
  if (!a.ok) return String(a.remark || a.uri).localeCompare(String(b.remark || b.uri));
  return (
    (a.time_total == null ? Infinity : a.time_total) -
    (b.time_total == null ? Infinity : b.time_total)
  );
}
