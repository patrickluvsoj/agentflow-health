import { useCallback, useEffect, useState } from "react";
import { fetchIndex, fetchWorkflow, triggerScan, type ScanIndex } from "./api";
import { Footer } from "./components/Footer";
import { Sidebar } from "./components/Sidebar";
import { WorkflowDetail } from "./components/WorkflowDetail";
import type { WorkflowManifest } from "./types/manifest";

export default function App() {
  const [index, setIndex] = useState<ScanIndex | null>(null);
  const [indexError, setIndexError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [manifest, setManifest] = useState<WorkflowManifest | null>(null);
  const [manifestError, setManifestError] = useState<string | null>(null);
  const [selectionNotice, setSelectionNotice] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);

  const loadIndex = useCallback(async (selectFirstError = false) => {
    try {
      const idx = await fetchIndex();
      setIndex(idx);
      setIndexError(null);
      if (selectFirstError && idx.workflows.length > 0) {
        const first = idx.workflows.find((w) => w.status === "error") ?? idx.workflows[0];
        setSelected(first.workflow_id);
      }
    } catch (e) {
      setIndexError(String(e instanceof Error ? e.message : e));
    }
  }, []);

  useEffect(() => {
    void loadIndex(true);
  }, [loadIndex]);

  useEffect(() => {
    if (!selected) return;
    setManifest(null);
    setManifestError(null);
    let cancelled = false;
    fetchWorkflow(selected)
      .then((loaded) => {
        if (!cancelled) setManifest(loaded);
      })
      .catch((error) => {
        if (!cancelled) {
          setManifest(null);
          setManifestError(String(error instanceof Error ? error.message : error));
        }
      });
    return () => { cancelled = true; };
  }, [selected, index?.generated_at]);

  useEffect(() => {
    if (!index || !selected) return;
    if (index.workflows.some((w) => w.workflow_id === selected)) return;
    const fallback = index.workflows.find((w) => w.status === "error") ?? index.workflows[0] ?? null;
    setManifest(null);
    setManifestError(null);
    if (fallback) {
      setSelected(fallback.workflow_id);
      setSelectionNotice(`Previously selected workflow disappeared after rescan; selected ${fallback.name} deterministically.`);
    } else {
      setSelected(null);
      setSelectionNotice("Previously selected workflow disappeared after rescan; no workflows remain.");
    }
  }, [index, selected]);

  // theme follows the scanned profile (5A); tokens are vendored (D15)
  useEffect(() => {
    document.documentElement.dataset.theme = index?.profile_theme ?? "default";
  }, [index?.profile_theme]);

  const onRescan = useCallback(async () => {
    setScanning(true);
    const res = await triggerScan();
    if (res.error) {
      setScanning(false);
      alert(res.error);
      return;
    }
    // poll for a fresh index (scan runs as a subprocess)
    const before = index?.generated_at;
    const poll = window.setInterval(async () => {
      try {
        const idx = await fetchIndex();
        if (idx.generated_at !== before) {
          window.clearInterval(poll);
          setScanning(false);
          setIndex(idx);
        }
      } catch { /* keep polling */ }
    }, 1500);
    window.setTimeout(() => { window.clearInterval(poll); setScanning(false); }, 600_000);
  }, [index?.generated_at, selected]);

  if (indexError) {
    return (
      <div style={{ padding: "3rem", fontFamily: "var(--font-mono)" }}>
        <h2 style={{ color: "var(--accent)" }}>No scan yet</h2>
        <p style={{ color: "var(--muted)" }}>{indexError}</p>
        <p>Run: <code>uv run agentflow-health scan --profile ~/.hermes/profiles/daily</code></p>
      </div>
    );
  }
  if (!index) return <div className="empty-state">loading…</div>;

  return (
    <div className="app-shell">
      <div className="app-body">
        <Sidebar index={index} selected={selected} onSelect={(id) => { setSelectionNotice(null); setSelected(id); }} />
        <main className="app-main">
          {selectionNotice && <div className="inspector-note mono">{selectionNotice}</div>}
          {manifest
            ? <WorkflowDetail manifest={manifest} />
            : selected
              ? manifestError
                ? <div role="alert" aria-label="workflow manifest error" className="empty-state">Could not load workflow manifest: {manifestError}</div>
                : <div className="empty-state">loading workflow…</div>
              : <div className="empty-state">No workflows found in this profile.<br />
                  Scanned: <code>{index.profile_path}</code></div>}
        </main>
      </div>
      <Footer index={index} scanning={scanning} onRescan={onRescan} />
    </div>
  );
}
