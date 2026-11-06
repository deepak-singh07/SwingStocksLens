import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { MODE_LABEL, nice, pct, rupees } from "../format";
import { capClaims, glanceOf, refNumbers } from "../notes";
import type { PickDetail } from "../types";
import { Evidence } from "./Evidence";
import { StatusBadge } from "./Lists";
import { Note } from "./Markdown";
import { PriceChart } from "./PriceChart";

const PARTS: Record<string, string> = { evidence: "Evidence", logic: "Logic", plan: "Plan", check: "Check", risks: "Risks" };
const CAPS: Record<string, number> = { evidence: 35, logic: 25, plan: 20, check: 10, risks: 10 };

/**
 * The stock detail page, short first: a summary card, the plan and the chart are
 * always visible; the full note, the evidence behind it and the reviewer's
 * scores open on demand.
 */
export function PickView({ pickId, refreshKey }: { pickId: number; refreshKey: number }) {
  const [pick, setPick] = useState<PickDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [noteOpen, setNoteOpen] = useState(false);
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const [active, setActive] = useState<string[]>([]);
  const [allClaims, setAllClaims] = useState(false);

  useEffect(() => {
    setActive([]);
    setAllClaims(false);
    setNoteOpen(false);
    setEvidenceOpen(false);
    api.pick(pickId).then(setPick).catch((e) => setError(e.message));
  }, [pickId, refreshKey]);

  const refs = useMemo(() => refNumbers(pick?.thesis ?? null), [pick?.thesis]);
  const values = useMemo(
    () => new Map((pick?.evidence ?? []).flatMap((e) => e.cites).map((c) => [c.id, c.value] as const)),
    [pick?.evidence],
  );
  const glance = useMemo(() => glanceOf(pick?.thesis ?? null), [pick?.thesis]);

  // Clicking a point's "i" opens the evidence table and brings the first of its rows into view.
  useEffect(() => {
    const n = active.length > 0 ? refs.get(active[0]) : undefined;
    if (n != null && evidenceOpen) {
      document.getElementById(`ref-${n}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }, [active, evidenceOpen, refs]);

  if (error) return <p className="bad">{error}</p>;
  if (!pick) return <p className="muted">Loading…</p>;

  const rate = async (rating: number) => {
    const next = pick.rating === rating ? 0 : rating;
    await api.feedback(pick.id, next);
    setPick({ ...pick, rating: next === 0 ? null : next });
  };
  const cite = (ids: string[]) => {
    setActive(ids);
    setEvidenceOpen(true);
  };
  const claims = pick.unsupported ?? [];
  const capped = capClaims(claims);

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

      <section className="panel glance">
        <h3>At a glance</h3>
        {pick.thesis ? (
          <dl className="glance-list">
            {glance.bull && <div><dt className="ok">Why it could move</dt><dd>{glance.bull}</dd></div>}
            {glance.bear && <div><dt className="bad">Evidence against</dt><dd>{glance.bear}</dd></div>}
            {glance.watch && <div><dt>What to watch</dt><dd>{glance.watch}</dd></div>}
          </dl>
        ) : (
          <p className="muted">No note was written for this pick.</p>
        )}
        {pick.signals && pick.signals.length > 0 && (
          <p className="tags">
            {pick.signals.map((s) => (
              <span key={s.name} className={`tag${s.warning ? " tag-warn" : ""}`} title={s.warning ? "A warning signal" : "A fired signal"}>
                {s.name.replace(/_/g, " ").toLowerCase()}
              </span>
            ))}
          </p>
        )}
        {pick.reason && <p className="muted">Ranked because: {pick.reason}</p>}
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

      <section className="panel">
        <PriceChart symbol={pick.symbol} entry={pick.entry} target={pick.target} stop={pick.stop} pickDate={pick.pickDate} />
      </section>

      {pick.thesis && (
        <details className="panel" open={noteOpen} onToggle={(e) => setNoteOpen((e.target as HTMLDetailsElement).open)}>
          <summary><b>Full note</b> <span className="muted">· click an "i" to see the evidence behind a point</span></summary>
          <Note text={pick.thesis} values={values} onCite={cite} />
        </details>
      )}

      {refs.size > 0 && (
        <Evidence refs={refs} values={values} active={active} open={evidenceOpen} onToggle={setEvidenceOpen} />
      )}

      <details className="panel">
        <summary>
          <b>Review</b>{" "}
          <span className="muted">{pick.judgeScore != null ? `· judge ${pick.judgeScore}/100` : "· not scored"}</span>
        </summary>
        {pick.scoreParts && (
          <ul className="parts">
            {Object.entries(pick.scoreParts).map(([k, v]) => (
              <li key={k}><span>{PARTS[k] ?? k}</span><meter value={v} max={CAPS[k] ?? 100} /><span>{v}/{CAPS[k]}</span></li>
            ))}
          </ul>
        )}
        {claims.length > 0 && (
          <>
            <p><b>Claims the reviewer could not support:</b></p>
            <ul className="claims-short">
              {(allClaims ? claims : capped.shown).map((u, i) => <li key={i}>{u}</li>)}
            </ul>
            {capped.hidden > 0 && (
              <button className="link" onClick={() => setAllClaims(!allClaims)}>
                {allClaims ? "Show fewer" : `Show all ${claims.length} (${capped.hidden} more, full wording)`}
              </button>
            )}
          </>
        )}
        <p className="muted">
          Written by {pick.provider ? `${pick.provider} · ${pick.model}` : "no model (note was declined)"}
          {pick.fallbackReason ? ` (first choice failed: ${pick.fallbackReason})` : ""}.
        </p>
      </details>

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
