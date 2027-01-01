import { useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import { getJSON, postSubscription } from "./api";
import type { FormState, HealthResponse, TestOptions } from "./types";
import { countLinks, isFileProtocol } from "./lib/format";
import { useTests } from "./hooks/useTests";
import { TestForm } from "./components/TestForm";
import { SingleResult } from "./components/SingleResult";
import { BulkResults } from "./components/BulkResults";

const DEFAULT_HINT =
  "supports vless, vmess, trojan, ss and socks · paste many at once for a bulk run";

const INITIAL_FORM: FormState = {
  subscription: "",
  uri: "",
  url: "https://www.google.com/generate_204",
  timeout: 5,
  workers: 4,
  exitIp: true,
};

export default function App() {
  const tests = useTests();
  const [form, setForm] = useState<FormState>(INITIAL_FORM);
  const [importStatus, setImportStatus] = useState(
    "Import links from a trusted public URL to review before testing.",
  );
  const [hint, setHint] = useState({ text: DEFAULT_HINT, color: "" });
  const [importing, setImporting] = useState(false);
  const uriRef = useRef<HTMLTextAreaElement>(null);
  const subscriptionRef = useRef<HTMLInputElement>(null);
  const urlRef = useRef<HTMLInputElement>(null);
  const importingRef = useRef(false);
  const formRef = useRef(form);
  formRef.current = form;

  const options: TestOptions = useMemo(
    () => ({
      url: form.url.trim(),
      timeout: form.timeout,
      workers: form.workers,
      exit_ip: form.exitIp,
    }),
    [form.url, form.timeout, form.workers, form.exitIp],
  );

  useEffect(() => {
    getJSON<HealthResponse>("/api/health")
      .then((data) => {
        if (data && data.xray === false) {
          setHint({
            text: "xray core is not installed - run ./setup.sh in the project folder",
            color: "#f2545b",
          });
        }
      })
      .catch(() => {
        if (isFileProtocol()) return;
        setHint({
          text:
            "server not reachable on " +
            location.host +
            " - start it with: python3 server.py",
          color: "#f2545b",
        });
      });
  }, []);

  function updateForm(patch: Partial<FormState>): void {
    setForm((current) => ({ ...current, ...patch }));
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    if (tests.busy || importing) return;
    const text = formRef.current.uri.trim();
    if (!text) {
      uriRef.current?.focus();
      return;
    }
    void tests.runTests(text, false, options);
  }

  function handlePaste(): void {
    if (!navigator.clipboard || !navigator.clipboard.readText) {
      uriRef.current?.focus();
      return;
    }
    navigator.clipboard
      .readText()
      .then((text) => {
        if (!text) {
          uriRef.current?.focus();
          return;
        }
        setForm((current) => {
          const existing = current.uri.trim();
          return {
            ...current,
            uri: existing ? existing + "\n" + text.trim() : text.trim(),
          };
        });
        uriRef.current?.focus();
      })
      .catch(() => {
        // Clipboard read needs a permission the browser may withhold; the
        // textarea is right there, so just focus it.
        uriRef.current?.focus();
      });
  }

  async function importSubscription(): Promise<void> {
    const url = formRef.current.subscription.trim();
    if (!url || tests.busy || importingRef.current) {
      subscriptionRef.current?.focus();
      return;
    }
    importingRef.current = true;
    setImporting(true);
    setImportStatus("Downloading subscription…");
    try {
      const data = await postSubscription(url, new AbortController());
      if (!data.ok) throw new Error(data.message);
      const existing = formRef.current.uri.trim();
      if (existing && !countLinks(existing)) {
        throw new Error("Clear the encoded subscription before importing more links.");
      }
      const uris = data.uris || [];
      setForm((current) => ({
        ...current,
        uri: (existing ? existing + "\n" : "") + uris.join("\n"),
        subscription: "",
      }));
      setImportStatus(
        "Added " + uris.length + " links. Review them before testing.",
      );
    } catch (error) {
      setImportStatus(
        error instanceof Error && error.name === "AbortError"
          ? "Subscription download timed out."
          : error instanceof Error
            ? error.message
            : String(error),
      );
    } finally {
      importingRef.current = false;
      setImporting(false);
    }
  }

  function handlePreset(url: string): void {
    updateForm({ url });
    urlRef.current?.focus();
  }

  return (
    <main>
      <h1>v2ray-config-tester</h1>
      <p className="sub">
        Paste a share link, pick a URL, and see whether the proxy actually connects.
      </p>

      <TestForm
        form={form}
        onChange={updateForm}
        onSubmit={handleSubmit}
        onImport={() => void importSubscription()}
        onCancel={tests.cancel}
        onPaste={handlePaste}
        onPreset={handlePreset}
        busy={tests.busy}
        busyLabel={tests.busyLabel}
        importing={importing}
        importStatus={importStatus}
        hintText={hint.text}
        hintColor={hint.color}
        uriRef={uriRef}
        subscriptionRef={subscriptionRef}
        urlRef={urlRef}
      />

      <SingleResult state={tests.single} />

      <BulkResults
        bulk={tests.bulk}
        busy={tests.busy}
        importing={importing}
        onRetry={() => tests.retryFailed(options)}
        onCopyWorking={tests.copyWorking}
        onExport={tests.exportResults}
      />
    </main>
  );
}
