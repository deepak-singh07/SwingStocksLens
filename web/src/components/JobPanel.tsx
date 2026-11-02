import { useEffect, useReducer } from "react";
import { followJob } from "../api";
import { JOB_LABEL } from "../format";
import type { JobEventName } from "../types";
import { Streaming } from "./Markdown";

interface ReadyPick {
  symbol: string;
  pickId: number;
  provider: string | null;
  model: string | null;
  fallback: string | null;
  score?: number;
  retried?: boolean;
}

interface JobView {
  step: string | null;
  done: number;
  total: number;
  shortlist: { count: number; multi: number } | null;
  texts: Record<string, string>;
  writing: string | null;
  picks: ReadyPick[];
  warnings: string[];
  summary: string | null;
  failure: string | null;
  reconnecting: boolean;
}

const empty: JobView = {
  step: null, done: 0, total: 0, shortlist: null, texts: {}, writing: null, picks: [], warnings: [], summary: null, failure: null, reconnecting: false,
};

type Action = { name: JobEventName; data: any };

function reduce(state: JobView, { name, data }: Action): JobView {
  if (name === "reconnecting") return { ...empty, reconnecting: true };
  if (state.reconnecting) state = { ...state, reconnecting: false };
  switch (name) {
    case "progress":
      return { ...state, step: data.step, done: data.done, total: data.total };
    case "shortlist_ready":
      return { ...state, shortlist: { count: data.count, multi: data.multi_query } };
    case "step_start":
      // a restart (the judge sent the note back) begins the note again
      return { ...state, writing: data.symbol, texts: { ...state.texts, [data.symbol]: "" } };
    case "text":
      return { ...state, writing: data.symbol, texts: { ...state.texts, [data.symbol]: (state.texts[data.symbol] ?? "") + data.text } };
    case "text_reset":
      return { ...state, texts: { ...state.texts, [data.symbol]: "" } };
    case "pick_ready":
      return {
        ...state,
        picks: [...state.picks, { symbol: data.symbol, pickId: data.pick_id, provider: data.provider, model: data.model, fallback: data.fallback_reason }],
      };
    case "judge_score":
      return {
        ...state,
        picks: state.picks.map((p) => (p.symbol === data.symbol ? { ...p, score: data.score, retried: data.retried } : p)),
      };
    case "error":
      return data.fatal ? { ...state, failure: data.message } : { ...state, warnings: [...state.warnings, data.message] };
    case "done":
      return { ...state, summary: data.summary, writing: null };
  }
}

interface Props {
  jobId: number;
  type: string;
  onFinished: () => void;
  onOpenPick: (pickId: number) => void;
}

/** Live view of one job: what step it is on, the note being written, and
 * each pick as it is saved. Works for any job type. */
export function JobPanel({ jobId, type, onFinished, onOpenPick }: Props) {
  const [view, dispatch] = useReducer(reduce, empty);

  useEffect(() => {
    return followJob(jobId, (name, data) => {
      dispatch({ name, data });
      if (name === "done" || (name === "error" && data.fatal)) onFinished();
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId]);

  const finished = view.summary != null || view.failure != null;
  const writingText = view.writing ? view.texts[view.writing] : null;

  return (
    <section className={`panel job ${view.failure ? "job-failed" : ""}`} aria-live="polite">
      <header>
        <h2>{JOB_LABEL[type] ?? type}</h2>
        {!finished && <span className="badge badge-running">Running</span>}
        {view.summary != null && <span className="badge badge-win">Done</span>}
        {view.failure != null && <span className="badge badge-loss">Failed</span>}
      </header>

      {view.reconnecting && !finished && (
        <p className="warn" role="status">Lost the connection to the app server. Reconnecting… (the job keeps running on the server)</p>
      )}
      {!finished && view.step && (
        <div className="progress">
          <span>{view.step}</span>
          {view.total > 1 && <progress value={view.done} max={view.total} />}
        </div>
      )}
      {view.shortlist && (
        <p>
          Shortlist: <b>{view.shortlist.count}</b> stocks ({view.shortlist.multi} passed more than one query).
        </p>
      )}
      {view.summary != null && <p className="ok">{view.summary}</p>}
      {view.failure != null && <p className="bad">{view.failure}</p>}
      {view.warnings.map((w, i) => <p key={i} className="warn">{w}</p>)}

      {view.picks.length > 0 && (
        <ul className="ready">
          {view.picks.map((p) => (
            <li key={p.pickId}>
              <button className="link" onClick={() => onOpenPick(p.pickId)}>{p.symbol}</button>
              {p.score != null && <span className="score">{p.score}/100{p.retried ? " (rewritten)" : ""}</span>}
              <span className="muted">
                {p.provider ? `${p.provider} · ${p.model}` : ""}{p.fallback ? ` · fell back: ${p.fallback}` : ""}
              </span>
            </li>
          ))}
        </ul>
      )}

      {!finished && view.writing && writingText != null && (
        <div className="writing">
          <h3>Writing: {view.writing}</h3>
          <Streaming text={writingText} />
        </div>
      )}
    </section>
  );
}
