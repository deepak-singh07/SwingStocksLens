import { useEffect, useState } from "react";
import { api } from "../api";
import { MODE_LABEL, nice } from "../format";
import type { RunDetail } from "../types";
import { PicksTable } from "./Lists";

/** One run: its picks, then the whole shortlist it came from. */
export function RunView({ runId, refreshKey, onOpenPick }: { runId: number; refreshKey: number; onOpenPick: (id: number) => void }) {
  const [run, setRun] = useState<RunDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.run(runId).then(setRun).catch((e) => setError(e.message));
  }, [runId, refreshKey]);

  if (error) return <p className="bad">{error}</p>;
  if (!run) return <p className="muted">Loading…</p>;

  return (
    <div>
      <h2>{MODE_LABEL[run.mode]} run · data as of {nice(run.dataAsOf)}</h2>
      {run.status === "failed" && (
        <p className="warn">This run was interrupted. Press the Find button again (before the next sync) to finish it; picks already saved are kept.</p>
      )}
      {run.notes?.map((n, i) => <p key={i} className="muted">Note: {n}</p>)}

      <section className="panel">
        <h3>Picks ({run.picks.length})</h3>
        <PicksTable picks={run.picks} onOpen={onOpenPick} />
      </section>

      <section className="panel">
        <h3>Shortlist ({run.shortlist.length})</h3>
        <table>
          <thead><tr><th>Stock</th><th>Queries passed</th><th>Pre-score</th><th></th></tr></thead>
          <tbody>
            {run.shortlist.map((s) => (
              <tr key={s.symbol} className={s.pickId ? "click" : ""} onClick={() => s.pickId && onOpenPick(s.pickId)}>
                <td><b>{s.symbol}</b></td>
                <td>{s.queriesPassed.join(", ")}{s.multiQuery && <span className="badge badge-warn">Multi-query</span>}</td>
                <td>{s.preScore.toFixed(1)}</td>
                <td>{s.pickId ? <span className="badge badge-win">Picked</span> : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
