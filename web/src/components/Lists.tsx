import { MODE_LABEL, STATUS_LABEL, nice, pct, rupees } from "../format";
import type { PickSummary, RunSummary } from "../types";

export function StatusBadge({ status }: { status: string }) {
  return <span className={`badge badge-${status}`}>{STATUS_LABEL[status] ?? status}</span>;
}

export function RunsTable({ runs, onOpen }: { runs: RunSummary[]; onOpen: (id: number) => void }) {
  if (runs.length === 0) return <p className="muted">No runs yet. Press Find Swing Picks or Find Recovery Picks.</p>;
  return (
    <table>
      <thead>
        <tr><th>When</th><th>Mode</th><th>Data as of</th><th>Shortlist</th><th>Picks</th><th>Run</th></tr>
      </thead>
      <tbody>
        {runs.map((r) => (
          <tr key={r.id} onClick={() => onOpen(r.id)} className="click">
            <td>{nice(r.createdAt.slice(0, 10))}</td>
            <td>{MODE_LABEL[r.mode]}</td>
            <td>{nice(r.dataAsOf)}</td>
            <td>{r.shortlistSize}</td>
            <td>{r.pickCount}</td>
            <td>
              {r.status === "failed" ? <span className="badge badge-loss">Interrupted – press the button again to resume</span>
                : r.status === "running" ? <span className="badge badge-running">Running</span>
                : <span className="badge badge-win">Done</span>}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function PicksTable({ picks, onOpen, showRun = false }: { picks: PickSummary[]; onOpen: (id: number) => void; showRun?: boolean }) {
  if (picks.length === 0) return <p className="muted">No picks here yet.</p>;
  return (
    <table>
      <thead>
        <tr>
          {showRun && <th>Run</th>}
          <th>#</th><th>Stock</th><th>Mode</th><th>Picked</th><th>Entry</th><th>Target</th><th>Stop</th><th>Judge</th><th>Result</th>
        </tr>
      </thead>
      <tbody>
        {picks.map((p) => (
          <tr key={p.id} onClick={() => onOpen(p.id)} className="click">
            {showRun && <td>{p.runId}</td>}
            <td>{p.rank}</td>
            <td><b>{p.symbol}</b>{p.sector && <span className="muted"> · {p.sector}</span>}</td>
            <td>{MODE_LABEL[p.mode]}</td>
            <td>{nice(p.pickDate)}</td>
            <td>{rupees(p.entry)}</td>
            <td>{rupees(p.target)}</td>
            <td>{rupees(p.stop)}</td>
            <td>{p.judgeScore ?? "–"}{p.lowConfidence && <span className="badge badge-warn">Low confidence</span>}</td>
            <td>
              <StatusBadge status={p.status} />
              {p.status !== "open" && p.endReturnPct != null && <span className="muted"> {pct(p.endReturnPct)}</span>}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
