import type { BulkEvent, BulkRequest, ErrorResponse, TestRequest, TestResult } from "./types";
import {
  BULK_TIMEOUT_MS,
  REQUEST_TIMEOUT_MS,
  SUBSCRIPTION_TIMEOUT_MS,
} from "./lib/format";

export function getJSON<T>(path: string): Promise<T> {
  return fetch(path, {
    headers: { Accept: "application/json" },
    cache: "no-store",
  }).then((response) => response.json() as Promise<T>);
}

export function postJSON<T>(
  path: string,
  body: unknown,
  controller: AbortController,
  timeoutMs?: number,
): Promise<T> {
  const limit = timeoutMs || REQUEST_TIMEOUT_MS;
  const timer = setTimeout(() => {
    controller.abort();
  }, limit);
  return fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal: controller.signal,
    cache: "no-store",
  })
    .then((response) => {
      return response.text().then((text) => {
        try {
          return JSON.parse(text) as T;
        } catch {
          throw new Error("HTTP " + response.status + ": server did not return JSON");
        }
      });
    })
    .then(
      (data) => {
        clearTimeout(timer);
        return data;
      },
      (error) => {
        clearTimeout(timer);
        throw error;
      },
    );
}

export async function postBulk(
  body: BulkRequest,
  controller: AbortController,
  onEvent: (event: BulkEvent) => void,
): Promise<void> {
  const timer = setTimeout(() => {
    controller.abort();
  }, BULK_TIMEOUT_MS);
  let reader: ReadableStreamDefaultReader<Uint8Array> | undefined;
  let completed = false;
  try {
    const response = await fetch("/api/bulk", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/x-ndjson" },
      body: JSON.stringify(body),
      signal: controller.signal,
      cache: "no-store",
    });
    if (
      !response.ok ||
      !/application\/x-ndjson/i.test(response.headers.get("Content-Type") || "")
    ) {
      const error = (await response.json()) as ErrorResponse;
      throw new Error(error.message || "bulk run failed");
    }
    reader = response.body!.getReader();
    const decoder = new TextDecoder();
    let pending = "";
    function receive(line: string): void {
      if (!line.trim()) return;
      const event = JSON.parse(line) as BulkEvent;
      if (event.type === "error") throw new Error(event.message || "bulk run failed");
      onEvent(event);
      if (event.type === "done") completed = true;
    }
    for (;;) {
      const chunk = await reader.read();
      pending += chunk.done
        ? decoder.decode()
        : decoder.decode(chunk.value, { stream: true });
      let newline: number;
      while ((newline = pending.indexOf("\n")) !== -1) {
        receive(pending.slice(0, newline));
        pending = pending.slice(newline + 1);
      }
      if (chunk.done) break;
    }
    if (pending.trim()) receive(pending);
    if (!completed) {
      throw new Error(
        "The connection ended before all configs finished. Completed results are kept below.",
      );
    }
  } catch (error) {
    if (error instanceof Error && error.name === "AbortError") {
      throw new Error(
        "The bulk run reached the 10-minute timeout. Completed results are kept below.",
      );
    }
    throw error;
  } finally {
    clearTimeout(timer);
    if (!completed) controller.abort();
    if (reader) reader.releaseLock();
  }
}

export async function postSubscription(
  url: string,
  controller: AbortController,
): Promise<{ ok: boolean; uris?: string[]; message?: string }> {
  return postJSON("/api/subscription", { url }, controller, SUBSCRIPTION_TIMEOUT_MS);
}

export async function runSingle(
  body: TestRequest,
  controller: AbortController,
): Promise<TestResult> {
  return postJSON<TestResult>("/api/test", body, controller);
}
