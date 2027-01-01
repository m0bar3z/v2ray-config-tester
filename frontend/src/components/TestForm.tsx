import type { FormEvent, RefObject } from "react";
import type { FormState } from "../types";

const PRESETS: Array<[string, string]> = [
  ["google", "https://www.google.com/generate_204"],
  ["youtube", "https://www.youtube.com/"],
  ["my ip", "https://api.ipify.org?format=json"],
  ["github", "https://github.com/"],
  ["instagram", "https://www.instagram.com/"],
];

interface TestFormProps {
  form: FormState;
  onChange: (patch: Partial<FormState>) => void;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  onImport: () => void;
  onCancel: () => void;
  onPaste: () => void;
  onPreset: (url: string) => void;
  busy: boolean;
  busyLabel: string | null;
  importing: boolean;
  importStatus: string;
  hintText: string;
  hintColor: string;
  uriRef: RefObject<HTMLTextAreaElement | null>;
  subscriptionRef: RefObject<HTMLInputElement | null>;
  urlRef: RefObject<HTMLInputElement | null>;
}

export function TestForm({
  form,
  onChange,
  onSubmit,
  onImport,
  onCancel,
  onPaste,
  onPreset,
  busy,
  busyLabel,
  importing,
  importStatus,
  hintText,
  hintColor,
  uriRef,
  subscriptionRef,
  urlRef,
}: TestFormProps) {
  const controlsDisabled = busy || importing;
  return (
    <form id="form" onSubmit={onSubmit}>
      <label htmlFor="subscription">subscription url</label>
      <div className="row">
        <input
          id="subscription"
          type="password"
          autoComplete="off"
          placeholder="https://…"
          value={form.subscription}
          onChange={(event) => onChange({ subscription: event.target.value })}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              onImport();
            }
          }}
          ref={subscriptionRef}
          disabled={importing}
        />
        <button
          type="button"
          className="ghost"
          id="import"
          onClick={onImport}
          disabled={controlsDisabled}
        >
          import
        </button>
      </div>
      <p className="hint" id="import-status" role="status">
        {importStatus}
      </p>

      <div className="label-row">
        <label htmlFor="uri">config</label>
        <button type="button" id="paste" className="link-btn" onClick={onPaste}>
          paste from clipboard
        </button>
      </div>
      <textarea
        id="uri"
        name="uri"
        rows={6}
        spellCheck={false}
        autoComplete="off"
        placeholder={
          "vless://uuid@server:443?security=reality&pbk=...&sni=...#name\n" +
          "one config per line, or paste a whole subscription at once"
        }
        value={form.uri}
        onChange={(event) => onChange({ uri: event.target.value })}
        ref={uriRef}
      />
      <p className="hint" id="uri-hint" style={hintColor ? { color: hintColor } : undefined}>
        {hintText}
      </p>

      <div className="row">
        <div className="field">
          <label htmlFor="url">test url</label>
          <input
            id="url"
            name="url"
            type="text"
            spellCheck={false}
            autoComplete="off"
            value={form.url}
            onChange={(event) => onChange({ url: event.target.value })}
            ref={urlRef}
          />
        </div>
        <div className="field small">
          <label htmlFor="timeout">timeout</label>
          <select
            id="timeout"
            name="timeout"
            value={form.timeout}
            onChange={(event) => onChange({ timeout: Number(event.target.value) })}
          >
            <option value={5}>5s</option>
            <option value={10}>10s</option>
            <option value={20}>20s</option>
            <option value={30}>30s</option>
          </select>
        </div>
        <div className="field small">
          <label htmlFor="workers">parallel tests</label>
          <select
            id="workers"
            value={form.workers}
            onChange={(event) => onChange({ workers: Number(event.target.value) })}
          >
            {[1, 2, 3, 4, 5, 6, 7, 8].map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </div>
      </div>

      <label className="check">
        <input
          type="checkbox"
          id="exitip"
          checked={form.exitIp}
          onChange={(event) => onChange({ exitIp: event.target.checked })}
        />
        <span>show exit ip</span>
      </label>

      <div className="presets">
        <span>try:</span>
        {PRESETS.map(([label, url]) => (
          <button key={label} type="button" data-url={url} onClick={() => onPreset(url)}>
            {label}
          </button>
        ))}
      </div>

      <div className="row">
        <button type="submit" id="submit" disabled={controlsDisabled}>
          {busy ? busyLabel || "testing..." : "test config"}
        </button>
        <button
          type="button"
          id="cancel"
          className={"ghost" + (busy ? "" : " hidden")}
          onClick={onCancel}
        >
          cancel
        </button>
      </div>
    </form>
  );
}
