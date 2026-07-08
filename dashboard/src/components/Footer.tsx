// Manifest-backed chrome ONLY (design decision 4A): profile path, scan time,
// evidence counts, attribution, redaction mode, Rescan. No live indicators,
// no throughput, no correlation ids — this is a scan-based tool.
import type { ScanIndex } from "../api";

export function Footer({ index, scanning, onRescan }: {
  index: ScanIndex; scanning: boolean; onRescan: () => void;
}) {
  const a = index.attribution;
  return (
    <footer className="mono" style={{
      display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap",
      borderTop: "1px solid var(--border)", background: "var(--panel)",
      padding: "6px 16px", fontSize: 11, color: "var(--muted)",
    }}>
      <span title="scanned profile">{index.profile_path}</span>
      <span>·</span>
      <span>scanned {index.generated_at.slice(0, 16).replace("T", " ")}</span>
      <span>·</span>
      <span>evidence {index.evidence_reused} reused / {index.evidence_derived} derived</span>
      <span>·</span>
      <span>chat sessions {a.attributed} attributed / {a.unattributed} unattributed</span>
      <span>·</span>
      <span>redactions {index.redactions_applied}</span>
      {index.partial && (
        <span style={{ color: "var(--warn)", fontWeight: 600 }}>PARTIAL SCAN</span>
      )}
      <span style={{ flex: 1 }} />
      <span>scanner v{index.scanner_version}</span>
      <button onClick={onRescan} disabled={scanning} aria-label="Rescan profile">
        {scanning ? "scanning…" : "Rescan"}
      </button>
    </footer>
  );
}
