from __future__ import annotations

# The `cases` ChromaDB collection (HLD): one past pick written as a short
# setup description, with how it ended and a 0-100 case score. Cases are
# written when Check Past Picks closes a pick (an open pick has no outcome
# yet, so it has nothing to teach), and the score is recomputed from the
# pick's judge score each time, so re-sending the same pick is harmless.

MIN_SHOWN_SCORE = 30  # cases below this are never shown as similar past cases
SIMILAR_LIMIT = 5


def clamp(score: float) -> float:
    return max(0.0, min(100.0, score))


def apply_outcome(score: float, status: str, end_return_pct: float | None) -> float:
    """The HLD's case-score table for the market result."""
    if status == "win":
        score += 10 * (1 - score / 100)
    elif status == "loss":
        score -= 15 * (score / 100)
    elif status == "timeout" and end_return_pct is not None:
        score += 3 if end_return_pct > 0 else -3
    return clamp(score)


def apply_rating(score: float, rating: int | None) -> float:
    """Optional thumbs up (+1) / down (-1), on top of the market result."""
    if rating == 1:
        score += 6 * (1 - score / 100)
    elif rating == -1:
        score -= 10 * (score / 100)
    return clamp(score)


def case_score(judge_score: float, status: str, end_return_pct: float | None, rating: int | None) -> float:
    return round(apply_rating(apply_outcome(clamp(judge_score), status, end_return_pct), rating), 2)


def describe(mode: str, sector: str | None, signals: list[str]) -> str:
    """The short setup description that gets embedded and searched."""
    return f"{mode} setup in {sector or 'unknown sector'}; signals: {', '.join(sorted(signals)) or 'none'}"


class CaseStore:
    """ChromaDB `cases` collection. `embedding_function` is injectable so
    tests never download the embedding model."""

    def __init__(self, path, embedding_function=None):
        import chromadb

        client = chromadb.PersistentClient(path=str(path))
        kwargs = {"embedding_function": embedding_function} if embedding_function else {}
        self.collection = client.get_or_create_collection("cases", **kwargs)

    def update(self, cases: list[dict]) -> list[str]:
        """Upserts closed picks and returns the pick ids that are now in sync.
        Low-confidence picks are never added (and count as done); picks with
        no usable outcome (`no_data`, `open`) are also skipped as done."""
        synced, ids, docs, metas = [], [], [], []
        for c in cases:
            pick_id = str(c["pick_id"])
            synced.append(pick_id)
            if c.get("low_confidence") or c["status"] not in ("win", "loss", "timeout"):
                continue
            signals = list(c.get("signals", []))
            ids.append(f"C:{pick_id}")
            docs.append(describe(c["mode"], c.get("sector"), signals))
            metas.append({
                "pick_id": pick_id, "mode": c["mode"], "signals": ",".join(sorted(signals)),
                "sector": c.get("sector") or "", "outcome": c["status"],
                "case_score": case_score(c["judge_score"], c["status"], c.get("end_return_pct"), c.get("rating")),
            })
        if ids:
            self.collection.upsert(ids=ids, documents=docs, metadatas=metas)
        return synced

    def similar(self, mode: str, sector: str | None, signals: list[str], limit: int = SIMILAR_LIMIT) -> list[dict]:
        """The most similar past cases of the same mode, best score filter applied."""
        if self.collection.count() == 0:
            return []
        where = {"$and": [{"mode": mode}, {"case_score": {"$gte": MIN_SHOWN_SCORE}}]}
        got = self.collection.query(
            query_texts=[describe(mode, sector, signals)], n_results=min(limit, self.collection.count()), where=where
        )
        return [
            {"pick_id": m["pick_id"], "outcome": m["outcome"], "case_score": m["case_score"],
             "sector": m["sector"] or None, "signals": [s for s in m["signals"].split(",") if s]}
            for m in got["metadatas"][0]
        ]
