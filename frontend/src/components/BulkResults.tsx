import type { BulkState } from "../hooks/useTests";
import type { BulkRow } from "../types";
import { STAGE_LABEL } from "../lib/format";

interface BulkResultsProps {
  bulk: BulkState;
  busy: boolean;
  importing: boolean;
  onRetry: () => void;
  onCopyWorking: () => void;
  onExport: () => void;
}

function BulkRowView({ row }: { row: BulkRow }) {
  const statusText = row.ok
    ? STAGE_LABEL[row.stage] === "working"
      ? "working"
      : "ok"
    : STAGE_LABEL[row.stage] || "failed";
  return (
    <tr>
      <td>
        <span className={"badge " + (row.ok ? "ok" : "bad")}>{statusText}</span>
      </td>
      <td>
        <span className="name" title={row.remark || row.uri}>
          {row.remark || "(unnamed)"}
        </span>
        <p className="why">{row.message}</p>
      </td>
      <td className="mono">
        {(row.address || "?") + (row.port ? ":" + row.port : "")}
      </td>
      <td className="c-num mono">{row.time_total != null ? row.time_total + "s" : "-"}</td>
      <td className="c-num mono">{row.http_code || "-"}</td>
      <td className="mono">{row.exit_ip || "-"}</td>
    </tr>
  );
}

export function BulkResults({
  bulk,
  busy,
  importing,
  onRetry,
  onCopyWorking,
  onExport,
}: BulkResultsProps) {
  if (!bulk.visible) return null;
  const failures = bulk.rows.length - bulk.working;
  const showRetry = !busy && failures > 0;
  const showEmpty = bulk.finished && bulk.working === 0;

  return (
    <section id="bulk" className="result" aria-live="polite">
      <div className="bulk-head">
        <div>
          <span id="bulk-badge" className={bulk.badgeClass}>
            {bulk.badgeText}
          </span>
          <p id="bulk-summary" className="bulk-summary">
            {bulk.summary}
          </p>
        </div>
        <div className="bulk-actions">
          <button
            type="button"
            id="retry"
            className={"ghost" + (showRetry ? "" : " hidden")}
            disabled={busy || importing}
            onClick={onRetry}
          >
            retry failed ({failures})
          </button>
          <button
            type="button"
            id="copy-working"
            className="ghost"
            disabled={!bulk.working}
            onClick={onCopyWorking}
          >
            copy working
          </button>
          <button
            type="button"
            id="export"
            className="ghost"
            disabled={!bulk.rows.length}
            onClick={onExport}
          >
            export
          </button>
        </div>
      </div>
      <p id="bulk-counter" className="bulk-counter">
        {bulk.counter}
      </p>
      <div className="progress" id="bulk-progress">
        <div id="bulk-bar" style={{ width: bulk.progress + "%" }} />
      </div>
      <table className="table">
        <thead>
          <tr>
            <th className="c-status">status</th>
            <th>name</th>
            <th>server</th>
            <th className="c-num">time</th>
            <th className="c-num">code</th>
            <th>exit ip</th>
          </tr>
        </thead>
        <tbody id="bulk-rows">
          {bulk.rows.map((row, index) => (
            <BulkRowView key={index} row={row} />
          ))}
        </tbody>
      </table>
      <p className={"empty" + (showEmpty ? "" : " hidden")} id="bulk-empty">
        nothing passed this run
      </p>
    </section>
  );
}
