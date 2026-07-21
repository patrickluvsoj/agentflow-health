// Manifest-backed chrome ONLY (design decision 4A): profile path, scan time,
// evidence counts, attribution, redaction mode, Rescan. No live indicators,
// no throughput, no correlation ids — this is a scan-based tool.
import type { ScanIndex } from "../api";

export function Footer({ index, scanning, onRescan }: {
  index: ScanIndex; scanning: boolean; onRescan: () => void;
}) {
  const a = index.attribution;
  return (
    <footer className="status-footer mono">
      <span title="scanned profile">{index.profile_path}</span>
      <span aria-hidden="true">·</span>
      <span>scanned {index.generated_at.slice(0, 16).replace("T", " ")}</span>
      <span aria-hidden="true">·</span>
      <span>evidence {index.evidence_reused} reused / {index.evidence_derived} derived</span>
      <span aria-hidden="true">·</span>
      <span>chat sessions {a.attributed} attributed / {a.unattributed} unattributed</span>
      <span aria-hidden="true">·</span>
      <span>redactions {index.redactions_applied}</span>
      {index.partial && <span className="status-footer-warning">PARTIAL SCAN</span>}
      <span className="status-footer-spacer" />
      <span>scanner v{index.scanner_version}</span>
      <button onClick={onRescan} disabled={scanning} aria-label="Rescan profile">
        {scanning ? "scanning…" : "Rescan"}
      </button>
    </footer>
  );
}
