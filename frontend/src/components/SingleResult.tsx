import { Fragment } from "react";
import type { SingleState } from "../hooks/useTests";

export function SingleResult({ state }: { state: SingleState }) {
  if (!state.visible) return null;
  return (
    <section id="result" className="result" aria-live="polite">
      <div className="verdict">
        <span id="badge" className={state.badgeClass}>
          {state.badgeText}
        </span>
        <p id="message">{state.message}</p>
      </div>
      <dl id="details" className="details">
        {state.details.map(([label, value], index) => (
          <Fragment key={index}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </Fragment>
        ))}
      </dl>
      {state.logLines.length > 0 && (
        <details id="logwrap" className="logwrap" open>
          <summary>xray log</summary>
          <pre id="log">{state.logLines.join("\n")}</pre>
        </details>
      )}
    </section>
  );
}
