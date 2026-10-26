import pytest

from engine.cases import CaseStore, apply_outcome, apply_rating, case_score
from test_announcements import FakeEmbedding


def test_case_score_follows_the_hld_table():
    assert apply_outcome(80, "loss", -5) == pytest.approx(68)  # the HLD's own example
    assert apply_outcome(80, "win", 10) == pytest.approx(82)
    assert apply_outcome(50, "timeout", 4) == 53 and apply_outcome(50, "timeout", -4) == 47
    assert apply_outcome(50, "open", None) == 50
    assert apply_rating(50, 1) == pytest.approx(53) and apply_rating(50, -1) == pytest.approx(45)
    assert apply_rating(50, None) == 50


def test_scores_stay_between_0_and_100():
    assert case_score(100, "win", 10, 1) <= 100 and case_score(0, "loss", -5, -1) >= 0


@pytest.fixture
def store(tmp_path):
    return CaseStore(tmp_path / "chroma", embedding_function=FakeEmbedding())


def case(pick_id, **over):
    base = dict(pick_id=pick_id, mode="swing", sector="IT", signals=["NEAR_ATH"], judge_score=80,
                status="loss", end_return_pct=-5.0, rating=None, low_confidence=False)
    return {**base, **over}


def test_update_returns_synced_ids_and_stores_the_score(store):
    assert store.update([case("1")]) == ["1"]
    meta = store.collection.get(ids=["C:1"])["metadatas"][0]
    assert meta["outcome"] == "loss" and meta["case_score"] == pytest.approx(68)


def test_sending_the_same_pick_again_does_not_double_count(store):
    store.update([case("1")])
    store.update([case("1")])
    store.update([case("1", rating=-1)])  # a later thumbs-down recomputes from the judge score
    got = store.collection.get()
    assert got["ids"] == ["C:1"] and got["metadatas"][0]["case_score"] == pytest.approx(68 - 10 * 0.68)


def test_low_confidence_and_undecided_picks_are_skipped_but_reported_done(store):
    done = store.update([case("1", low_confidence=True), case("2", status="no_data"), case("3", status="open")])
    assert done == ["1", "2", "3"] and store.collection.count() == 0


def test_similar_filters_by_mode_and_drops_cases_below_30(store):
    store.update([case("1"), case("2", mode="recovery"), case("3", judge_score=20)])  # 3 -> score 14
    got = store.similar("swing", "IT", ["NEAR_ATH"])
    assert [c["pick_id"] for c in got] == ["1"]
    assert got[0]["outcome"] == "loss" and got[0]["signals"] == ["NEAR_ATH"]


def test_similar_on_an_empty_store_is_empty(store):
    assert store.similar("swing", None, []) == []
