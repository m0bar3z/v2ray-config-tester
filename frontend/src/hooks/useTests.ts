import { useCallback, useReducer, useRef, useState } from "react";
import type { BulkEvent, BulkRow, TestOptions, TestResult } from "../types";
import { postBulk, runSingle } from "../api";
import { STAGE_LABEL, compareRows, connectionHelp, countLinks, isFileProtocol, kib, ms } from "../lib/format";
import { copyWithNote } from "../lib/clipboard";

export interface SingleState {
  visible: boolean;
  badgeClass: string;
  badgeText: string;
  message: string;
  details: Array<[string, string]>;
  logLines: string[];
}

export interface BulkState {
  visible: boolean;
  rows: BulkRow[];
  total: number;
  skipped: number;
  working: number;
  retrying: boolean;
  finished: boolean;
  badgeClass: string;
  badgeText: string;
  summary: string;
  counter: string;
  progress: number;
}

const initialSingle: SingleState = {
  visible: false,
  badgeClass: "badge",
  badgeText: "…",
  message: "",
  details: [],
  logLines: [],
};

const initialBulk: BulkState = {
  visible: false,
  rows: [],
  total: 0,
  skipped: 0,
  working: 0,
  retrying: false,
  finished: false,
  badgeClass: "badge",
  badgeText: "…",
  summary: "testing…",
  counter: "0 / 0 tested",
  progress: 0,
};

type BulkAction =
  | { type: "hide" }
  | { type: "begin"; pending: number }
  | { type: "beginRetry" }
  | { type: "event"; event: BulkEvent }
  | { type: "fail"; cancelled: boolean; message: string }
  | { type: "note"; note: string };

function bulkReducer(state: BulkState, action: BulkAction): BulkState {
  switch (action.type) {
    case "hide":
      return { ...state, visible: false };
    case "begin": {
      const pending = action.pending;
      return {
        ...state,
        visible: true,
        rows: [],
        total: pending,
        skipped: 0,
        working: 0,
        retrying: false,
        finished: false,
        badgeClass: "badge",
        badgeText: "running",
        summary: pending ? `testing ${pending} configs…` : "reading subscription…",
        counter: `0 / ${pending || "…"} tested`,
        progress: 0,
      };
    }
    case "beginRetry":
      return { ...state, retrying: true, finished: false, badgeText: "retrying" };
    case "event":
      return applyBulkEvent(state, action.event);
    case "fail": {
      const message = action.cancelled ? "Stopped" : action.message;
      return {
        ...state,
        badgeClass: "badge " + (action.cancelled ? "warn" : "bad"),
        badgeText: action.cancelled ? "cancelled" : "interrupted",
        summary:
          message +
          " · " +
          state.rows.length +
          " results kept · " +
          state.working +
          " working",
      };
    }
    case "note":
      return { ...state, summary: action.note };
  }
}

function applyBulkEvent(state: BulkState, event: BulkEvent): BulkState {
  let rows = state.rows;
  let working = state.working;
  let total = state.total;
  let skipped = state.skipped;
  const retrying = state.retrying;

  if (event.type === "start" && !retrying) {
    total = event.total;
    skipped = event.skipped;
  } else if (event.type === "result") {
    let list = rows;
    // Keep old failures visible until their individual replacements arrive.
    if (retrying) {
      const old = list.findIndex((item) => item.uri === event.result.uri);
      if (old !== -1) {
        list = list.slice();
        list.splice(old, 1);
      }
    }
    // Insert only the new row; keep existing rows usable while probes run.
    let low = 0;
    let high = list.length;
    while (low < high) {
      const mid = (low + high) >>> 1;
      if (compareRows(event.result, list[mid]) < 0) high = mid;
      else low = mid + 1;
    }
    list = list.slice();
    list.splice(low, 0, event.result);
    rows = list;
    if (event.result.ok) working += 1;
  }

  const finished = event.type === "done";
  const fastest = working ? rows[0] : null;
  const inRetry = retrying && !finished;
  const eventDone = "done" in event ? event.done : 0;
  const eventTotal = "total" in event ? event.total : 0;
  const done = inRetry ? eventDone : rows.length;
  const displayTotal = inRetry ? eventTotal : total;

  return {
    ...state,
    rows,
    working,
    total,
    skipped,
    finished,
    badgeClass: "badge" + (working ? " ok" : finished ? " bad" : ""),
    badgeText: finished ? (working ? "working" : "none") : inRetry ? "retrying" : "running",
    counter: done + " / " + displayTotal + (inRetry ? " retried" : " tested"),
    summary:
      rows.length +
      " / " +
      total +
      " tested · " +
      working +
      " working" +
      (fastest && fastest.time_total != null ? " · fastest " + fastest.time_total + "s" : "") +
      (skipped ? " · " + skipped + " line(s) skipped, not share links" : ""),
    progress: displayTotal ? (done / displayTotal) * 100 : 0,
  };
}

function makeSingle(data: TestResult): SingleState {
  const ok = data.ok === true;
  let badgeClass = "badge " + (ok ? "ok" : "bad");
  let badgeText = ok ? "working" : STAGE_LABEL[data.stage] || "failed";
  const message = data.message || (ok ? "config is usable" : "test failed");

  const details: Array<[string, string]> = [];
  const addRow = (label: string, value: string | number | null | undefined): void => {
    if (value == null || value === "") return;
    details.push([label, String(value)]);
  };

  const server = data.address ? data.address + (data.port ? ":" + data.port : "") : "-";
  addRow("scheme", data.scheme);
  addRow("server", server);
  if (data.remark) addRow("name", data.remark);
  addRow("tested", data.url);
  if (data.http_code) addRow("status", "HTTP " + data.http_code);
  addRow("total time", ms(data.time_total));
  addRow("tls handshake", ms(data.time_appconnect));
  addRow("downloaded", kib(data.size_download));
  if (data.exit_ip) {
    addRow("exit ip", data.exit_ip + (data.exit_country ? " (" + data.exit_country + ")" : ""));
  }

  const logLines = data.log && data.log.length ? data.log : [];

  if (ok && data.time_total != null) {
    const rating = data.time_total < 1 ? "fast" : data.time_total < 3 ? "ok" : "slow";
    if (rating === "slow") {
      badgeClass = "badge warn";
      badgeText = "slow";
    }
  }

  return { visible: true, badgeClass, badgeText, message, details, logLines };
}

export function useTests() {
  const [single, setSingle] = useState<SingleState>(initialSingle);
  const [bulk, dispatchBulk] = useReducer(bulkReducer, initialBulk);
  const [busy, setBusy] = useState(false);
  const [busyLabel, setBusyLabel] = useState<string | null>(null);
  const activeRef = useRef<{ controller: AbortController; cancelled: boolean } | null>(null);

  const runTests = useCallback(async (text: string, retry: boolean, opts: TestOptions) => {
    if (activeRef.current) return;

    if (isFileProtocol()) {
      setSingle(
        makeSingle({ ok: false, stage: "error", message: connectionHelp(null) }),
      );
      return;
    }

    const many = retry || countLinks(text) !== 1;
    const active = { controller: new AbortController(), cancelled: false };
    activeRef.current = active;

    setBusy(true);
    setBusyLabel(retry ? "retrying…" : many ? "testing all…" : null);
    setSingle((state) => ({ ...state, visible: false }));

    if (retry) {
      dispatchBulk({ type: "beginRetry" });
    } else if (many) {
      const pending = countLinks(text);
      dispatchBulk({ type: "begin", pending });
    } else {
      dispatchBulk({ type: "hide" });
    }

    try {
      if (many) {
        await postBulk(
          { text, ...opts, stream: true },
          active.controller,
          (event) => dispatchBulk({ type: "event", event }),
        );
      } else {
        const data = await runSingle({ uri: text, ...opts }, active.controller);
        setSingle(makeSingle(data));
      }
    } catch (error) {
      if (many) {
        dispatchBulk({
          type: "fail",
          cancelled: active.cancelled,
          message: error instanceof Error ? error.message : String(error),
        });
      } else if (active.cancelled) {
        setSingle({
          visible: true,
          badgeClass: "badge warn",
          badgeText: "cancelled",
          message: "Test stopped.",
          details: [],
          logLines: [],
        });
      } else {
        setSingle(
          makeSingle({ ok: false, stage: "error", message: connectionHelp(error) }),
        );
      }
    } finally {
      activeRef.current = null;
      setBusy(false);
      setBusyLabel(null);
    }
  }, []);

  const cancel = useCallback(() => {
    const active = activeRef.current;
    if (active) {
      active.cancelled = true;
      active.controller.abort();
    }
  }, []);

  const retryFailed = useCallback(
    (opts: TestOptions) => {
      const failed = bulk.rows.filter((row) => !row.ok);
      void runTests(
        failed.map((row) => row.uri).join("\n"),
        true,
        opts,
      );
    },
    [bulk.rows, runTests],
  );

  const noteBulk = useCallback((note: string) => {
    dispatchBulk({ type: "note", note });
  }, []);

  const copyWorking = useCallback(() => {
    const working = bulk.rows.filter((row) => row.ok).map((row) => row.uri);
    // Blank line between configs so the list stays readable when pasted into
    // a file; the parser skips blank lines, so this round-trips cleanly.
    copyWithNote(
      working.join("\n\n"),
      working.length + " working config(s) copied",
      noteBulk,
    );
  }, [bulk.rows, noteBulk]);

  const exportResults = useCallback(() => {
    if (!bulk.rows.length) return;
    const lines = bulk.rows.map((row) =>
      [
        row.ok ? "OK" : "FAIL",
        row.time_total != null ? row.time_total + "s" : "-",
        row.http_code || "-",
        row.exit_ip || "-",
        row.remark || row.address || "",
        row.message,
        row.uri,
      ].join("\t"),
    );
    copyWithNote(lines.join("\n"), "results copied as TSV", noteBulk);
  }, [bulk.rows, noteBulk]);

  return {
    single,
    bulk,
    busy,
    busyLabel,
    runTests,
    cancel,
    retryFailed,
    copyWorking,
    exportResults,
  };
}
