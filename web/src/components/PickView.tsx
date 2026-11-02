import { useEffect, useState } from "react";
import { api } from "../api";
import { MODE_LABEL, nice, pct, rupees } from "../format";
import type { PickDetail } from "../types";
import { StatusBadge } from "./Lists";
import { Chip, Markdown } from "./Markdown";
import { PriceChart } from "./PriceChart";

const PARTS: Record<string, string> = { evidence: "Evidence", logic: "Logic", plan: "Plan", check: "Check", risks: "Risks" };
const CAPS: Record<string, number> = { evidence: 35, logic: 25, plan: 20, check: 10, risks: 10 };

/** The stock detail page: chart, thesis with evidence chips, plan, outcome, feedback. */
export function PickView({ pickId, refreshKey }: { pickId: number; refreshKey: number }) {
  const [pick, setPick] = useState<PickDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.pick(pickId).then(setPick).catch((e) => setError(e.message));
  }, [pickId, refreshKey]);

  if (error) return <p className="bad">{error}</p>;
  if (!pick) return <p className="muted">Loading…</p>;

  const rate = async (rating: number) => {
    const next = pick.rating === rating ? 0 : rating;
    await api.feedback(pick.id, next);
    setPick({ ...pick, rating: next === 0 ? null : next });
  };
  const cites = pick.evidence.flatMap((e) => e.cites);

  return (
    <div className="pick">
      <header className="pick-head">
        <div>
          <h2>{pick.symbol} <StatusBadge status={pick.status} /></h2>
          <p className="muted">
            {MODE_LABEL[pick.mode]} pick #{pick.rank} · {pick.sector ?? "sector unknown"} · picked {nice(pick.pickDate)}
          </p>
        </div>
        <div className="score-box">
          <span className="big">{pick.judgeScore ?? "–"}</span><span>/100 judge</span>
          {pick.lowConfidence && <span className="badge badge-warn">Low confidence</span>}
        </div>
      </header>

      {pick.lowConfidence && pick.judgeScore == null && (
        <p className="warn">
          This note has not been scored: the AI providers were rate limited when it was judged. Read it with extra care.
        </p>
      )}
      {pick.lowConfidence && pick.judgeScore != null && (
        <p className="warn">
          The reviewer was not satisfied with this note even after one rewrite{pick.judgeNote ? ` (${pick.judgeNote})` : ""}. Treat it with extra care.
        </p>
      )}

      <section className="panel">
        <PriceChart symbol={pick.symbol} entry={pick.entry} target={pick.target} stop={pick.stop} pickDate={pick.pickDate} />
      </section>

      <section className="panel plan">
        <h3>Plan</h3>
        <dl>
          <div><dt>Entry</dt><dd>{rupees(pick.entry)}</dd></div>
          <div><dt>Target</dt><dd className="ok">{rupees(pick.target)} <small>(+10%)</small></dd></div>
          <div><dt>Stop</dt><dd className="bad">{rupees(pick.stop)} <small>(−5%)</small></dd></div>
          <div><dt>Window</dt><dd>{pick.windowDays} trading days</dd></div>
        </dl>
        <p className="muted">Levels are set by the app from the closing price on the pick date, not by the AI.</p>
      </section>

      {pick.signals && pick.signals.length > 0 && (
        <section className="panel">
          <h3>Signals</h3>
          <ul className="signals">
            {pick.signals.map((s) => (
              <li key={s.name} className={s.warning ? "warn" : ""}>
                <b>{s.name.replace(/_/g, " ").toLowerCase()}</b>{s.warning ? " (warning)" : ""}
                <span className="chips">{s.evidence_ids.map((id) => <Chip key={id} id={id} />)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="panel">
        <h3>Thesis</h3>
        {pick.thesis ? <Markdown text={pick.thesis} cites={cites} /> : <p className="muted">No note was written for this pick.</p>}
      </section>

      {pick.evidence.length > 0 && (
        <section className="panel">
          <h3>Evidence behind each claim</h3>
          <ul className="claims">
            {pick.evidence.map((e, i) => (
              <li key={i}>
                <p>{e.claim}</p>
                <div className="chips">{e.cites.map((c) => <Chip key={c.id} id={c.id} value={c.value} />)}</div>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="panel">
        <h3>Review</h3>
        {pick.scoreParts && (
          <ul className="parts">
            {Object.entries(pick.scoreParts).map(([k, v]) => (
              <li key={k}><span>{PARTS[k] ?? k}</span><meter value={v} max={CAPS[k] ?? 100} /><span>{v}/{CAPS[k]}</span></li>
            ))}
          </ul>
        )}
        {pick.unsupported && pick.unsupported.length > 0 && (
          <>
            <p><b>Claims the reviewer could not support:</b></p>
            <ul>{pick.unsupported.map((u, i) => <li key={i}>{u}</li>)}</ul>
          </>
        )}
        <p className="muted">
          Written by {pick.provider ? `${pick.provider} · ${pick.model}` : "no model (note was declined)"}
          {pick.fallbackReason ? ` (first choice failed: ${pick.fallbackReason})` : ""}.
        </p>
      </section>

      <section className="panel">
        <h3>Outcome</h3>
        {pick.status === "open" ? (
          <p className="muted">Still open. Press Check Past Picks to see whether it hit the target or the stop.</p>
        ) : (
          <dl>
            <div><dt>Result</dt><dd><StatusBadge status={pick.status} /></dd></div>
            {pick.closedOn && <div><dt>Closed</dt><dd>{nice(pick.closedOn)}{pick.daysTaken != null ? ` (day ${pick.daysTaken})` : ""}</dd></div>}
            <div><dt>Return</dt><dd>{pct(pick.endReturnPct)}</dd></div>
            <div><dt>Biggest gain</dt><dd>{pct(pick.maxGainPct)}</dd></div>
            <div><dt>Biggest drop</dt><dd>{pct(pick.maxDropPct)}</dd></div>
          </dl>
        )}
        <div className="rate">
          <span>Was this useful?</span>
          <button className={pick.rating === 1 ? "on" : ""} onClick={() => rate(1)} aria-label="Thumbs up">👍</button>
          <button className={pick.rating === -1 ? "on" : ""} onClick={() => rate(-1)} aria-label="Thumbs down">👎</button>
        </div>
      </section>
    </div>
  );
}
