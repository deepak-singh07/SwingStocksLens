from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, TypedDict

import duckdb
from langgraph.graph import END, START, StateGraph

from .announcements import EvidenceStore
from .cases import CaseStore
from .config import settings
from .features import feature_id
from .llm import LLM, AllProvidersFailed, LLMRefused
from .outcomes import STOP_MULT, TARGET_MULT, WINDOW_DAYS
from .ranking import code_score
from .research_prep import prepare_research
from .signals import SIGNALS

# The HLD's "Step F": N1 summary (Haiku) -> N2 rank (Sonnet) -> N3 write-up
# (Sonnet, streamed) -> N4 judge (Sonnet) -> one retry of N3 for weak picks
# -> Save. Code computes every number; the model only reasons over the
# numbers and announcement text it is handed, and must cite each claim by id.

CANDIDATES = 25
NOTE_WORDS = 300  # the length the write-up is asked to keep to
MIN_PICKS, MAX_PICKS = 5, 10
PASS_SCORE = 60
# Max input tokens per step, from the HLD. Tokens are estimated, not
# counted (len/3 is deliberately conservative for English + numbers).
N1_BUDGET, N2_BUDGET, N4_BUDGET = 12_000, 10_000, 10_000
SCORE_CAPS = {"evidence": 35, "logic": 25, "plan": 20, "check": 10, "risks": 10}

_CITE = re.compile(r"\[((?:M|E):[^\]\s,]+)\]")


def estimate_tokens(text: str) -> int:
    return len(text) // 3 + 1


# ---------- pure helpers (tested directly) ----------


def fit_to_budget(items: list, render: Callable[[list], str], budget: int) -> tuple[list, int]:
    """Drop the lowest-ranked (last) items until the rendered prompt fits;
    returns the kept items and how many were left out (the HLD's rule)."""
    kept = list(items)
    while len(kept) > 1 and estimate_tokens(render(kept)) > budget:
        kept.pop()
    return kept, len(items) - len(kept)


@dataclass
class Grounding:
    cited: list[str]
    invalid: list[str]  # cited ids that don't exist for this run
    uncited_sentences: int

    @property
    def ok(self) -> bool:
        """The HLD: a missing or made-up id scores 0 for grounding."""
        return bool(self.cited) and not self.invalid


def _sentences(text: str):
    for line in text.splitlines():
        line = line.strip().lstrip("-*0123456789. ").strip()
        if not line or line.startswith("#"):
            continue
        sentences: list[str] = []
        for part in re.split(r"(?<=[.!?])\s+", line):
            # A tag that trails the full stop ("... today. [M:X:pe]") belongs to the sentence before it.
            if sentences and not _CITE.sub("", part).strip():
                sentences[-1] += " " + part
            else:
                sentences.append(part)
        yield from sentences


def check_grounding(text: str, valid_ids: set[str]) -> Grounding:
    cited = list(dict.fromkeys(_CITE.findall(text)))
    invalid = [c for c in cited if c not in valid_ids]
    uncited = sum(1 for x in _sentences(text) if len(x.split()) >= 4 and not _CITE.search(x))
    return Grounding(cited, invalid, uncited)


def extract_claims(text: str) -> list[dict]:
    """Each cited sentence of a note with the ids it cites -- what the
    pick_evidence table stores and the report's evidence chips link to."""
    claims = []
    for sentence in _sentences(text):
        ids = list(dict.fromkeys(_CITE.findall(sentence)))
        if ids:
            claims.append({"text": _CITE.sub("", sentence).strip(), "ids": ids})
    return claims


# ---------- short citation ids ----------
# The model cites with short aliases ([m7] for a measurement, [e2] for an
# announcement) instead of the full ids ([M:ABC:return_6m_pct]). A long id costs
# ~12 tokens and is repeated in the note and again in the judge's input; an alias
# costs 2-3. Code expands the aliases straight after the note is written, so
# grounding, storage and the report only ever see the full ids.

_SHORT = re.compile(r"\[([me]\d+)\]")
_BARE = re.compile(r"\[?\b([me]\d+)\b\]?")


@dataclass
class Aliases:
    full: dict[str, str] = field(default_factory=dict)  # "m7" -> "M:ABC:return_6m_pct"
    short: dict[str, str] = field(default_factory=dict)  # "M:ABC:return_6m_pct" -> "m7"
    short_form: bool = True  # False: the "alias" of every id is the id itself (the switch is off)

    def add(self, prefix: str, full_id: str) -> None:
        if full_id not in self.short:
            alias = f"{prefix}{sum(1 for a in self.full if a[0] == prefix) + 1}"
            self.full[alias], self.short[full_id] = full_id, alias


def build_aliases(symbol: str, stock: dict, short: bool = True) -> Aliases:
    """Deterministic for a stock, so the writer, the judge and a rewrite all
    agree on what [m7] means. With short=False every id stands for itself, so
    the whole pipeline behaves as it did before short ids (the settings switch
    ENGINE_SHORT_CITATION_IDS=false)."""
    aliases = Aliases(short_form=short)
    ids = [("m", feature_id(symbol, name)) for name, value in stock["features"].items() if value is not None]
    ids += [("e", i) for i in [e["id"] for e in stock["evidence"]] + list(stock["peer_events"])
            + list(stock["events_near_move_start"])]
    for prefix, full_id in ids:
        if short:
            aliases.add(prefix, full_id)
        else:
            aliases.full[full_id] = aliases.short[full_id] = full_id
    return aliases


def judge_value(full_id: str, value, aliases: Aliases):
    """What the judge is shown for a cited id. Under a short alias the id no
    longer says what it is, so the name goes with the value; otherwise the id
    (the dictionary key) already carries it."""
    if not aliases.short_form:
        return value
    parts = full_id.split(":")
    return f"{':'.join(parts[2:])} = {value}" if full_id.startswith("M:") else f"{parts[1]} {parts[2]}: {value}"


def expand_aliases(text: str, aliases: Aliases, symbol: str) -> str:
    """[m7] -> [M:ABC:return_6m_pct]. An alias the stock doesn't have becomes an
    id that cannot exist, so grounding flags it like any made-up citation.
    Full ids (a model that ignored the short form) pass through untouched."""
    def one(match):
        full = aliases.full.get(match.group(1))
        return f"[{full}]" if full else f"[M:{symbol}:?{match.group(1)}]"
    return _SHORT.sub(one, text)


def compress_aliases(text: str, aliases: Aliases) -> str:
    return _CITE.sub(lambda m: f"[{aliases.short[m.group(1)]}]" if m.group(1) in aliases.short else m.group(0), text)


def humanize(text: str, aliases: Aliases) -> str:
    """A judge's remark that names [m7] or e2 -> the measurement or announcement
    it stands for, so nothing the reader sees is a code."""
    def one(match):
        full = aliases.full.get(match.group(1))
        if not full:
            return match.group(0)
        return full.split(":", 2)[2] if full.startswith("M:") else " ".join(full.split(":")[1:3])
    return _BARE.sub(one, text)


def shown_id(invalid_id: str) -> str:
    """An unknown alias is stored as M:ABC:?m99; the writer should be told m99."""
    parts = invalid_id.split(":", 2)
    return parts[2].lstrip("?") if len(parts) == 3 and parts[0] == "M" and parts[2].startswith("?") else invalid_id


def plan_levels(entry: float, mode: str) -> dict:
    """Entry, target and stop come from code, never from the model."""
    return {
        "entry": round(entry, 2),
        "target": round(entry * TARGET_MULT, 2),
        "stop": round(entry * STOP_MULT, 2),
        "window_days": WINDOW_DAYS[mode],
    }


@dataclass
class Verdict:
    symbol: str
    score: int
    parts: dict
    unsupported: list[str]
    grounding_ok: bool
    invalid_ids: list[str]
    low_confidence: bool = False
    note: str | None = None
    judged: bool = True  # False when no provider could judge the note (rate limits)


def needs_rewrite(v: "Verdict") -> bool:
    """Below the pass mark, or citing an id that doesn't exist -- a made-up
    id is disqualifying however well the rest scores."""
    if not v.judged:
        return False  # nothing to act on; asking the writer again would not help
    return v.score < PASS_SCORE or bool(v.invalid_ids)


def score_from_parts(raw: dict, grounding: Grounding) -> tuple[int, dict]:
    parts = {k: max(0, min(int(raw.get(k, 0)), cap)) for k, cap in SCORE_CAPS.items()}
    if not grounding.ok:
        parts["evidence"] = 0
    return sum(parts.values()), parts


# ---------- prompts ----------

_SYSTEM_COMMON = (
    "You are a research assistant for an Indian-equity swing trader. Every number comes from the data "
    "you are given; you never invent figures, prices, dates or news. Currency is rupees."
)

N1_SYSTEM = _SYSTEM_COMMON + " Summarise each stock in exactly 3 short lines using only the numbers and signals given."
N2_SYSTEM = _SYSTEM_COMMON + (
    f" Pick the {MIN_PICKS}-{MAX_PICKS} stocks most likely to move 10-20% in the mode's window, one short reason each. "
    "Prefer a mix across sector themes over many stocks from one theme. Use only stocks from the list."
)
def n3_system(short_ids: bool = True) -> str:
    example = ("(like [m3] for a measurement, [e1] for an announcement), each id in its own brackets, like [m3][e1]. "
               if short_ids else
               "(like [M:ABC:pe] for a measurement, [E:ABC:2026-10-03:1] for an announcement), each id in its own "
               "brackets, like [M:ABC:pe][E:ABC:2026-10-03:1]. ")
    return _SYSTEM_COMMON + (
        f" Write a markdown research note on ONE stock, about {NOTE_WORDS} words in all, with exactly these sections "
        "in this order: '## Why it could move 10-20%', '## Cause and effect', '## Evidence against', "
        "'## What to watch'. "
        "Start every section with one sentence that sums it up on its own (the app shows these as the summary), then "
        "at most three short supporting sentences or bullets; 'Cause and effect' is three sentences at most. "
        "Every sentence that states a fact MUST end with one or two citation tags in square brackets, using ONLY the "
        "ids in the data " + example +
        "Never repeat a number you have already given in an earlier section: refer back to it in words. "
        "Do not cite an id that is not in the data. If a measurement you want is not listed, it is unknown: say so "
        "rather than guess. Do not state entry, target or stop prices (the app adds them). Do not recommend buying."
    )


N3_SYSTEM = n3_system(True)
N4_SYSTEM = _SYSTEM_COMMON + (
    " You are a strict judge of research notes. For each note, score: evidence (0-35: claims backed by the cited "
    "values shown to you), logic (0-25), plan (0-20: specific, usable conditions to watch), check (0-10: says how "
    "to verify or what would prove it wrong), risks (0-10: honest evidence against). List every claim whose "
    "number or statement does not match the cited value shown to you, or has no real support, as unsupported."
)

N1_SCHEMA = {
    "type": "object",
    "properties": {"summaries": {"type": "array", "items": {
        "type": "object",
        "properties": {"symbol": {"type": "string"}, "lines": {"type": "array", "items": {"type": "string"}}},
        "required": ["symbol", "lines"], "additionalProperties": False}}},
    "required": ["summaries"], "additionalProperties": False,
}
N2_SCHEMA = {
    "type": "object",
    "properties": {"picks": {"type": "array", "items": {
        "type": "object",
        "properties": {"symbol": {"type": "string"}, "reason": {"type": "string"}},
        "required": ["symbol", "reason"], "additionalProperties": False}}},
    "required": ["picks"], "additionalProperties": False,
}
N4_SCHEMA = {
    "type": "object",
    "properties": {"verdicts": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "symbol": {"type": "string"},
            **{k: {"type": "integer"} for k in SCORE_CAPS},
            "unsupported": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["symbol", *SCORE_CAPS, "unsupported"], "additionalProperties": False}}},
    "required": ["verdicts"], "additionalProperties": False,
}


def _round(v):
    return round(v, 2) if isinstance(v, float) else v


def _stock_block(symbol: str, stock: dict, aliases: "Aliases | None") -> str:
    lines = [f"## {symbol}  signals: {', '.join(stock['signals']) or 'none'}"]
    for name, value in stock["features"].items():
        if value is not None:
            tag = f"[{aliases.short[feature_id(symbol, name)]}] " if aliases else ""
            lines.append(f"{tag}{name} = {_round(value)}")
    return "\n".join(lines)


def _evidence_lines(stock: dict, aliases: Aliases) -> list[str]:
    return [f"[{aliases.short[e['id']]}] ({e['date']}, {e['type']}) {e['text']}" for e in stock["evidence"]]


def _event_lines(event_ids: list[str], aliases: Aliases) -> list[str]:
    """An alias alone would hide whose announcement it is, so the company and date stay."""
    return [f"[{aliases.short[i]}] {' '.join(i.split(':')[1:3])}" for i in event_ids]


def valid_ids_for(symbol: str, stock: dict, prepared: dict) -> set[str]:
    """Every id the model may cite for this stock: its own measurements and
    announcement chunks, plus its peers' announcement chunks (peer_events)."""
    ids = set(stock["feature_ids"].values())
    ids |= {e["id"] for e in stock["evidence"]}
    ids |= set(stock["peer_events"]) | set(stock["events_near_move_start"])
    return ids


# ---------- pipeline ----------


class State(TypedDict, total=False):
    prepared: dict
    scores: dict  # symbol -> code pre-score
    candidates: list  # symbols, best first
    notes: list
    summaries: dict
    ranked: list  # [{symbol, reason}]
    writeups: dict
    feedback: dict
    to_write: list
    attempt: int
    verdicts: dict
    models: dict  # step -> {provider, model, fallback_reason} for N1/N2
    writers: dict  # symbol -> who wrote the (latest) note
    judged_by: dict  # symbol -> who judged it
    result: dict


@dataclass
class Pipeline:
    llm: LLM
    mode: str
    # Live events (pick_start / text / text_reset / pick_restart / pick_ready) go to this
    # callback, held here rather than in the graph state so a retry can
    # never mix up the stream (the HLD's queue-outside-state rule).
    emit: Callable[[dict], None] = lambda event: None
    extra_notes: list = field(default_factory=list)
    max_picks: int = MAX_PICKS
    short_ids: bool = True  # the model cites with [m7]-style aliases (settings.short_citation_ids)

    # N1 ---------------------------------------------------------------
    def n1_summary(self, state: State) -> State:
        prepared, candidates = state["prepared"], state["candidates"]
        render = lambda syms: "\n\n".join(_stock_block(s, prepared["stocks"][s], None) for s in syms)
        kept, dropped = fit_to_budget(candidates, render, N1_BUDGET)
        notes = list(state.get("notes", []))
        if dropped:
            notes.append(f"N1: {dropped} lowest-ranked stock(s) left out to fit the input limit")
        out, used = self.llm.complete_json(step="n1_summary", system=N1_SYSTEM, user=render(kept), schema=N1_SCHEMA)
        summaries = {s["symbol"]: s["lines"] for s in out["summaries"] if s["symbol"] in kept}
        return {"summaries": summaries, "notes": notes, "candidates": kept, "models": {**state.get("models", {}), "n1_summary": used.used()}}

    # N2 ---------------------------------------------------------------
    def n2_rank(self, state: State) -> State:
        prepared, candidates, summaries = state["prepared"], state["candidates"], state["summaries"]
        themes = prepared["themes"]

        def render(syms):
            body = "\n".join(f"{s}: " + " | ".join(summaries.get(s, ["(no summary)"])) for s in syms)
            return f"Mode: {self.mode}\nSector themes among these stocks: {json.dumps(themes)}\n\n{body}"

        kept, dropped = fit_to_budget(candidates, render, N2_BUDGET)
        notes = list(state.get("notes", []))
        if dropped:
            notes.append(f"N2: {dropped} lowest-ranked stock(s) left out to fit the input limit")
        out, used = self.llm.complete_json(step="n2_rank", system=N2_SYSTEM, user=render(kept), schema=N2_SCHEMA)
        ranked, seen = [], set()
        for pick in out["picks"]:  # drop anything the model made up or repeated
            if pick["symbol"] in kept and pick["symbol"] not in seen:
                seen.add(pick["symbol"])
                ranked.append({"symbol": pick["symbol"], "reason": pick["reason"]})
        ranked = ranked[:self.max_picks]
        for symbol in kept:  # top up from the code ranking if the model returned too few valid picks
            if len(ranked) >= min(MIN_PICKS, len(kept), self.max_picks):
                break
            if symbol not in seen:
                seen.add(symbol)
                ranked.append({"symbol": symbol, "reason": "Ranked by the code score (the model returned too few valid picks)."})
        return {"ranked": ranked, "notes": notes, "to_write": [r["symbol"] for r in ranked], "attempt": 0, "feedback": {},
                "models": {**state.get("models", {}), "n2_rank": used.used()}}

    # N3 ---------------------------------------------------------------
    def n3_writeup(self, state: State) -> State:
        prepared = state["prepared"]
        writeups = dict(state.get("writeups", {}))
        writers = dict(state.get("writers", {}))
        reasons = {r["symbol"]: r["reason"] for r in state["ranked"]}
        for symbol in state["to_write"]:
            stock = prepared["stocks"][symbol]
            aliases = build_aliases(symbol, stock, self.short_ids)
            user = [_stock_block(symbol, stock, aliases), "", "Announcements:",
                    *(_evidence_lines(stock, aliases) or ["(none on file)"])]
            if stock["peer_events"]:
                user += ["", "Recent positive announcements by sector peers (cite these ids):",
                         *_event_lines(stock["peer_events"], aliases)]
            if stock["events_near_move_start"]:
                user += ["", f"Announcements near when the move began ({stock['move_start']}):",
                         *_event_lines(stock["events_near_move_start"], aliases)]
            if stock.get("similar_cases"):
                user += ["", "Similar past picks and how they ended (context only; do not cite or quote them):",
                         *(f"- {c['outcome']} (case score {c['case_score']:.0f}), signals: {', '.join(c['signals']) or 'none'}"
                           for c in stock["similar_cases"])]
            theme = next((s for s, members in prepared["themes"].items() if symbol in members), None)
            if theme:
                user += ["", f"Sector theme: {theme} ({', '.join(prepared['themes'][theme])} are all on the shortlist)"]
            user = [f"Mode: {self.mode}. Ranking reason: {reasons[symbol]}", ""] + user
            feedback = state.get("feedback", {}).get(symbol)
            if feedback:
                user += ["", "A reviewer rejected your previous draft for these reasons; fix them:", feedback]
            self.emit({"event": "pick_restart" if feedback else "pick_start", "symbol": symbol})
            def on_text(chunk, s=symbol):
                # None means the provider failed mid-note: the UI clears what it showed so far.
                self.emit({"event": "text_reset", "symbol": s} if chunk is None else {"event": "text", "symbol": s, "text": chunk})

            try:
                text, used = self.llm.stream_text(step="n3_writeup", system=n3_system(self.short_ids), user="\n".join(user), on_text=on_text)
                writeups[symbol] = expand_aliases(text, aliases, symbol)  # from here on only full ids
                writers[symbol] = used.used()
            except (LLMRefused, AllProvidersFailed) as e:
                writeups[symbol] = ""
                writers[symbol] = {"provider": None, "model": None, "fallback_reason": str(e)}
                self.emit({"event": "pick_declined", "symbol": symbol, "message": str(e)})
        return {"writeups": writeups, "writers": writers, "attempt": state.get("attempt", 0) + 1}

    # N4 ---------------------------------------------------------------
    def n4_judge(self, state: State) -> State:
        prepared, writeups = state["prepared"], state["writeups"]
        verdicts = dict(state.get("verdicts", {}))
        pending = list(state["to_write"])
        judged_by = dict(state.get("judged_by", {}))

        groundings, blocks, aliases_by = {}, {}, {}
        for symbol in pending:
            text, stock = writeups.get(symbol, ""), prepared["stocks"][symbol]
            if not text:  # the model declined to write it: nothing to judge
                verdicts[symbol] = Verdict(symbol, 0, {k: 0 for k in SCORE_CAPS}, [], False, [], True, "The model declined to write this note")
                continue
            valid = valid_ids_for(symbol, stock, prepared)
            g = groundings[symbol] = check_grounding(text, valid)
            aliases = aliases_by[symbol] = build_aliases(symbol, stock, self.short_ids)
            values = {feature_id(symbol, n): _round(v) for n, v in stock["features"].items() if v is not None}
            values.update({e["id"]: e["text"] for e in stock["evidence"]})
            # The judge reads the short form too: a shorter note and a shorter value list.
            shown = {aliases.short[i]: judge_value(i, values[i], aliases)
                     for i in g.cited if i in values and i in aliases.short}
            blocks[symbol] = (
                f"### {symbol}\nNOTE:\n{compress_aliases(text, aliases)}\n\nCODE CHECK: cited ids that do not exist: {g.invalid or 'none'}; "
                f"factual-looking sentences with no citation: {g.uncited_sentences}\n"
                f"VALUES FOR THE CITED IDS:\n{json.dumps(shown, default=str)}"
            )

        # One note per call: a small request fits every provider's per-minute
        # limit, and one failure costs one score instead of a whole batch.
        for s in blocks:
            g = groundings[s]
            try:
                # Always its own call, never folded into the N3 prompt, even on the same provider.
                out, used = self.llm.complete_json(step="n4_judge", system=N4_SYSTEM, user=blocks[s], schema=N4_SCHEMA)
            except AllProvidersFailed as e:
                # Keep the note, flagged as not judged, instead of failing the whole run.
                verdicts[s] = Verdict(s, 0, {k: 0 for k in SCORE_CAPS}, [], g.ok, g.invalid, True,
                                      "Not judged: every AI provider was unavailable (rate limits)", judged=False)
                self.emit({"event": "judge_failed", "symbol": s, "message": str(e)})
                continue
            judged_by[s] = used.used()
            r = {v["symbol"]: v for v in out["verdicts"]}.get(s, {})
            total, parts = score_from_parts(r, g)
            unsupported = [humanize(u, aliases_by[s]) for u in r.get("unsupported", [])]
            verdicts[s] = Verdict(s, total, parts, unsupported, g.ok, g.invalid,
                                  note=None if r else "The judge returned no verdict for this note")
        return {"verdicts": verdicts, "judged_by": judged_by}

    def route(self, state: State) -> str:
        weak = [s for s in state["to_write"] if needs_rewrite(state["verdicts"][s])
                and state["verdicts"][s].note != "The model declined to write this note"]
        if weak and state["attempt"] < 2:
            return "retry"
        return "save"

    def prepare_retry(self, state: State) -> State:
        weak = [s for s in state["to_write"] if needs_rewrite(state["verdicts"][s])
                and state["verdicts"][s].note != "The model declined to write this note"]
        feedback = {}
        for s in weak:
            v = state["verdicts"][s]
            reasons = []
            if v.invalid_ids:
                reasons.append(f"you cited ids that do not exist: {', '.join(shown_id(i) for i in v.invalid_ids)}")
            if not v.grounding_ok and not v.invalid_ids:
                reasons.append("no claim carried a citation")
            reasons += [f"unsupported: {u}" for u in v.unsupported]
            feedback[s] = "; ".join(reasons) or f"overall score {v.score}/100 was below {PASS_SCORE}"
        return {"to_write": weak, "feedback": feedback}

    # Save -------------------------------------------------------------
    def save(self, state: State) -> State:
        prepared, mode = state["prepared"], self.mode
        picks = []
        for rank, r in enumerate(state["ranked"], start=1):
            symbol = r["symbol"]
            stock, verdict = prepared["stocks"][symbol], state["verdicts"][symbol]
            low = verdict.low_confidence or needs_rewrite(verdict)
            fired = [
                {"name": n, "warning": SIGNALS[n].warning,
                 "evidence_ids": [stock["feature_ids"][i] for i in SIGNALS[n].inputs if i in stock["feature_ids"]]}
                for n in stock["signals"]
            ]
            writer = state.get("writers", {}).get(symbol, {})
            judge = state.get("judged_by", {}).get(symbol, {})
            note = state["writeups"].get(symbol, "")
            values = {e["id"]: e["text"] for e in stock["evidence"]}
            values.update({feature_id(symbol, n): _round(v) for n, v in stock["features"].items() if v is not None})
            claims = [{**c, "values": {i: values.get(i) for i in c["ids"]}} for c in extract_claims(note)]
            picks.append({
                "rank": rank, "symbol": symbol, "reason": r["reason"],
                "sector": stock.get("sector"),
                "claims": claims,
                # which model wrote and judged this note (and why it wasn't the first choice)
                "provider": writer.get("provider"), "model": writer.get("model"),
                "fallback_reason": writer.get("fallback_reason"),
                "judge_provider": judge.get("provider"), "judge_model": judge.get("model"),
                **plan_levels(stock["features"]["close"], mode),
                "note": state["writeups"].get(symbol, ""),
                # Signals are listed by code so a fired signal always appears, even if the note skipped it.
                "signals": fired,
                "judge_score": verdict.score if verdict.judged else None, "score_parts": verdict.parts,
                "unsupported_claims": verdict.unsupported, "invalid_citations": verdict.invalid_ids,
                "low_confidence": low,
                "judge_note": verdict.note,
            })
        for p in picks:
            self.emit({"event": "pick_ready", "symbol": p["symbol"], "rank": p["rank"], "provider": p["provider"],
                       "model": p["model"], "fallback_reason": p["fallback_reason"], "judge_score": p["judge_score"],
                       "low_confidence": p["low_confidence"], "pick": p})
        return {"result": {
            "as_of": prepared["as_of"], "mode": mode, "picks": picks, "models": state.get("models", {}),
            "themes": prepared["themes"], "notes": state.get("notes", []) + self.extra_notes,
            "candidates_considered": len(state["candidates"]),
        }}

    def build(self):
        g = StateGraph(State)
        g.add_node("n1", self.n1_summary)
        g.add_node("n2", self.n2_rank)
        g.add_node("n3", self.n3_writeup)
        g.add_node("n4", self.n4_judge)
        g.add_node("retry", self.prepare_retry)
        g.add_node("save", self.save)
        g.add_edge(START, "n1")
        g.add_edge("n1", "n2")
        g.add_edge("n2", "n3")
        g.add_edge("n3", "n4")
        g.add_conditional_edges("n4", self.route, {"retry": "retry", "save": "save"})
        g.add_edge("retry", "n3")
        g.add_edge("save", END)
        return g.compile()


def run_research(
    con: duckdb.DuckDBPyConnection,
    store: EvidenceStore,
    llm: LLM,
    mode: str,
    as_of: date,
    queries_passed: dict[str, int],
    emit: Callable[[dict], None] = lambda event: None,
    case_store: CaseStore | None = None,
    max_picks: int = MAX_PICKS,
    short_ids: bool | None = None,
) -> dict:
    """Shortlist in, judged research notes out. Steps A-E (numbers, signals,
    graph, pre-score cut to 25, retrieval) are plain code; then the LLM
    steps run as a LangGraph."""
    prepared = prepare_research(con, store, mode, as_of, queries_passed, case_store)
    # Stocks with no price on the as-of date have no features: they can't be researched.
    live = {s: q for s, q in queries_passed.items() if prepared["stocks"][s]["features"]}
    scores = {
        s: code_score(prepared["stocks"][s]["features"], prepared["stocks"][s]["signals"], q) for s, q in live.items()
    }
    candidates = sorted(live, key=lambda s: (-scores[s], s))[:CANDIDATES]
    notes = []
    if len(live) < len(queries_passed):
        notes.append(f"{len(queries_passed) - len(live)} shortlisted stock(s) had no price on {as_of} and were skipped")
    if not candidates:
        return {"as_of": as_of.isoformat(), "mode": mode, "picks": [], "themes": {}, "notes": notes + ["Nothing to research"],
                "candidates_considered": 0}
    pipeline = Pipeline(llm=llm, mode=mode, emit=emit, extra_notes=notes, max_picks=max(1, max_picks),
                        short_ids=settings.short_citation_ids if short_ids is None else short_ids)
    final = pipeline.build().invoke({"prepared": prepared, "scores": scores, "candidates": candidates, "notes": []})
    return final["result"]
