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
    fetchWorkflow(selected).then(setManifest).catch(() => setManifest(null));
  }, [selected]);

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
          if (selected) fetchWorkflow(selected).then(setManifest).catch(() => {});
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
  if (!index) return <div style={{ padding: "3rem", color: "var(--muted)" }}>loading…</div>;

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100vh", minWidth: 1024 }}>
      <div style={{ display: "flex", flex: 1, minHeight: 0 }}>
        <Sidebar index={index} selected={selected} onSelect={setSelected} />
        <main style={{ flex: 1, overflow: "auto", padding: "1rem 1.5rem" }}>
          {manifest
            ? <WorkflowDetail manifest={manifest} />
            : selected
              ? <div style={{ color: "var(--muted)" }}>loading workflow…</div>
              : <div style={{ color: "var(--muted)" }}>No workflows found in this profile.<br />
                  Scanned: <code>{index.profile_path}</code></div>}
        </main>
      </div>
      <Footer index={index} scanning={scanning} onRescan={onRescan} />
    </div>
  );
}
