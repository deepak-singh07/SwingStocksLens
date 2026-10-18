from datetime import date

import pytest

from engine.announcements import (
    AnnouncementRecord, EvidenceStore, chunk_text, evidence_id, sync_announcements, to_chunks,
)


class FakeEmbedding:
    """Deterministic stand-in so tests never download the real model."""

    def __init__(self):
        pass

    def __call__(self, input):
        return [[float(len(t) % 7), float(sum(map(ord, t)) % 11), 1.0] for t in input]

    @staticmethod
    def name():
        return "fake"

    def get_config(self):
        return {}

    @staticmethod
    def build_from_config(config):
        return FakeEmbedding()

    def embed_query(self, input):
        return self(input)

    def embed_documents(self, input):
        return self(input)

    def is_legacy(self):
        return False

    def default_space(self):
        return "cosine"

    def supported_spaces(self):
        return ["cosine", "l2", "ip"]


def _rec(seq, symbol="AAA", day=date(2026, 10, 3), desc="Financial Results", text="Results are out."):
    return AnnouncementRecord(str(seq), symbol, day, desc, text, "http://x/y.pdf")


@pytest.fixture
def store(tmp_path):
    return EvidenceStore(tmp_path / "chroma", embedding_function=FakeEmbedding())


def test_evidence_id_format():
    assert evidence_id("TATAMOTORS", date(2026, 10, 3), 1) == "E:TATAMOTORS:2026-10-03:1"


def test_chunking_splits_on_sentences_and_keeps_long_sentence_whole():
    assert chunk_text("One. Two. Three.", max_chars=10) == ["One. Two.", "Three."]
    long = "x" * 50 + "."
    assert chunk_text(long, max_chars=10) == [long]


def test_ids_number_per_symbol_per_day_in_nse_sequence_order():
    chunks = to_chunks([_rec(20, text="Second."), _rec(10, text="First."), _rec(5, symbol="BBB", text="Other.")])
    assert {c[0]: c[1] for c in chunks} == {
        "E:AAA:2026-10-03:1": "First.",
        "E:AAA:2026-10-03:2": "Second.",
        "E:BBB:2026-10-03:1": "Other.",
    }


def test_reingesting_the_same_day_does_not_duplicate(store):
    store.add([_rec(1)])
    store.add([_rec(1)])
    assert len(store.latest("AAA")) == 1


def test_latest_is_newest_first_and_respects_as_of(store):
    store.add([_rec(1, day=date(2026, 10, 1)), _rec(2, day=date(2026, 10, 9)), _rec(3, symbol="BBB")])
    assert [c["date"] for c in store.latest("AAA")] == ["2026-10-09", "2026-10-01"]
    assert [c["date"] for c in store.latest("AAA", as_of=date(2026, 10, 5))] == ["2026-10-01"]
    assert store.latest("AAA")[0]["type"] == "Financial Results"


def test_search_is_limited_to_the_symbol(store):
    store.add([_rec(1, text="Order win."), _rec(2, symbol="BBB", text="Order win.")])
    assert {h["symbol"] for h in store.search("AAA", "order", limit=5)} == {"AAA"}


def test_sync_announcements_stores_what_the_fetcher_returns(store):
    class F:
        def fetch(self, a, b):
            return [_rec(1)]

    assert sync_announcements(store, F(), date(2026, 10, 1), date(2026, 10, 5)) == 1
