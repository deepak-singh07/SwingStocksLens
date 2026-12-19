import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { JobPanel } from "./components/JobPanel";
import { PicksTable, RunsTable } from "./components/Lists";
import { PickView } from "./components/PickView";
import { RunView } from "./components/RunView";
import { daysOld, nice } from "./format";
import type { PickSummary, RunSummary, Status } from "./types";

type Route = { page: "home" } | { page: "run"; id: number } | { page: "pick"; id: number };

function parseHash(): Route {
  const [, kind, id] = window.location.hash.match(/^#\/(run|pick)\/(\d+)/) ?? [];
  return kind ? { page: kind as "run" | "pick", id: Number(id) } : { page: "home" };
}

const go = (hash: string) => { window.location.hash = hash; };

export default function App() {
  const [route, setRoute] = useState<Route>(parseHash());
  const [status, setStatus] = useState<Status | null>(null);
  const [job, setJob] = useState<{ id: number; type: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [openPicks, setOpenPicks] = useState<PickSummary[]>([]);
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    const onHash = () => setRoute(parseHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const [s, r, p] = await Promise.all([api.status(), api.runs(), api.picks("open")]);
      setStatus(s);
      setRuns(r);
      setOpenPicks(p);
      setRefreshKey((k) => k + 1);
      // After a page reload, pick up a job that is still going.
      setJob((current) => current ?? (s.runningJob ? { id: s.runningJob.id, type: s.runningJob.type } : null));
    } catch (e) {
      setMessage((e as Error).message);
    }
  }, []);

  useEffect(() => { refresh(); }, [refresh]);

  const running = busy || status?.runningJob != null;

  const start = async (type: string, call: () => Promise<{ jobId: number; runId?: number | null }>) => {
    setMessage(null);
    setBusy(true);
    try {
      const started = await call();
      setJob({ id: started.jobId, type });
      setStatus((s) => (s ? { ...s, runningJob: { id: started.jobId, type, status: "running", runId: started.runId ?? null, startedAt: "" } } : s));
    } catch (e) {
      setMessage((e as Error).message);  // e.g. "Sync Market Data is running, try again when it finishes."
    } finally {
      setBusy(false);
    }
  };

  // The HLD: "Data is 3 days old. Sync first?" -- a warning, never a block.
  const find = (type: "swing" | "recovery") => {
    const age = daysOld(status?.dataAsOf ?? null);
    if (age != null && age >= 3 && window.confirm(`Data is ${age} days old. Sync first?\n\nOK = sync now, Cancel = continue with the old data.`)) {
      return start("sync", api.sync);
    }
    return start(type, type === "swing" ? api.findSwing : api.findRecovery);
  };

  const age = daysOld(status?.dataAsOf ?? null);

  return (
    <div className="app">
      <header className="top">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true"><span>🔎</span></span>
          <div className="brand-copy">
            <h1><a href="#/">SwingStocksLens</a></h1>
            <p>Sharper research. Clearer setups.</p>
          </div>
        </div>
        <p className={`asof ${age != null && age >= 3 ? "stale" : ""}`}>
          <span className="asof-dot" aria-hidden="true" />
          {status?.dataAsOf ? <>Market data <b>{nice(status.dataAsOf)}</b>{age != null && age >= 3 ? ` · ${age} days old` : ""}</> : "Market data not synced"}
        </p>
      </header>

      <nav className="actions" aria-label="Actions">
        <div className="pick-actions">
          <button className="action-card swing-action" onClick={() => find("swing")} disabled={running}>
            <span className="action-icon" aria-hidden="true">↗</span>
            <span className="action-copy">
              <span className="action-title">Find Swing Picks</span>
              <span className="action-description">Momentum setups for near-term moves</span>
            </span>
            <span className="action-arrow" aria-hidden="true">→</span>
          </button>
          <button className="action-card recovery-action" onClick={() => find("recovery")} disabled={running}>
            <span className="action-icon" aria-hidden="true">◒</span>
            <span className="action-copy">
              <span className="action-title">Find Recovery Picks</span>
              <span className="action-description">Quality companies rebounding from a dip</span>
            </span>
            <span className="action-arrow" aria-hidden="true">→</span>
          </button>
        </div>
        <div className="utility-actions">
          <button className="utility-button" onClick={() => start("sync", api.sync)} disabled={running}>
            <span aria-hidden="true">⟳</span> Sync Market Data
          </button>
          <button className="utility-button" onClick={() => start("validate", api.checkPast)} disabled={running}>
            <span aria-hidden="true">✓</span> Check Past Picks
          </button>
        </div>
      </nav>

      {message && (
        <p className="banner bad" role="alert">
          {message} <button className="link" onClick={() => { setMessage(null); refresh(); }}>Try again</button>
        </p>
      )}
      {status && !status.dataAsOf && !message && (
        <p className="banner">No market data yet. Press <b>Sync Market Data</b> first; the first sync takes a while.</p>
      )}
      {status?.runningJob && !job && <p className="banner">A job is running…</p>}

      {job && (
        <JobPanel
          key={job.id}
          jobId={job.id}
          type={job.type}
          onFinished={refresh}
          onOpenPick={(id) => go(`#/pick/${id}`)}
        />
      )}

      <main>
        {route.page !== "home" && <p><a href="#/">← All runs</a></p>}
        {route.page === "home" && (
          <>
            <section className="panel">
              <h2>Open picks ({openPicks.length})</h2>
              <PicksTable picks={openPicks} showRun onOpen={(id) => go(`#/pick/${id}`)} />
            </section>
            <section className="panel">
              <h2>Runs</h2>
              <RunsTable runs={runs} onOpen={(id) => go(`#/run/${id}`)} />
            </section>
          </>
        )}
        {route.page === "run" && <RunView runId={route.id} refreshKey={refreshKey} onOpenPick={(id) => go(`#/pick/${id}`)} />}
        {route.page === "pick" && <PickView pickId={route.id} refreshKey={refreshKey} />}
      </main>

      <footer>
        Research aid only, not investment advice. Past results do not predict future ones.
      </footer>
    </div>
  );
}
