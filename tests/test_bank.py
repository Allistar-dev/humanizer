from humanizer.bank import Bank, chunk_text
from humanizer.textstats import words

from .conftest import FANTASY_TEXT, KITCHEN_TEXT


def test_chunk_text_respects_bounds():
    chunks = chunk_text(FANTASY_TEXT)
    assert chunks
    assert all(80 <= len(words(c)) <= 400 for c in chunks)


def test_chunk_text_drops_headings():
    text = "CHAPTER ONE\n\n" + FANTASY_TEXT
    assert not any(c.startswith("CHAPTER ONE") for c in chunk_text(text))


def test_add_document_is_idempotent_and_replaces(bank):
    again = bank.add_document("Kitchen Days", "Test Author", "literary", KITCHEN_TEXT)
    assert again["status"] == "unchanged"
    changed = bank.add_document("Kitchen Days", "Test Author", "literary", KITCHEN_TEXT + "\n\n" + FANTASY_TEXT[:2000])
    assert changed["status"] == "replaced"
    assert bank.stats()["documents"] == 3


def test_stats_group_by_genre(bank):
    st = bank.stats()
    assert st["documents"] == 3
    assert set(st["genres"]) == {"heroic_fantasy", "literary", "dialogue_drama"}
    assert st["words"] > 1000


def test_search_finds_lexically_matching_passages(bank):
    hits = bank.search("The king lifted his sword and the queen watched the dragon from the temple.", k=3)
    assert hits
    assert hits[0].title == "The Sword Road"
    assert "sword" in hits[0].matched or "dragon" in hits[0].matched


def test_search_respects_genre_filter(bank):
    hits = bank.search("The kettle and the bread and the butter in the pantry.", genres=["literary"], k=3)
    assert hits and all(h.genre == "literary" for h in hits)


def test_search_caps_passages_per_document(bank):
    hits = bank.search("sword king queen dragon knight temple banner soldier river shield", k=6, per_doc=2)
    per = {}
    for h in hits:
        per[h.doc_id] = per.get(h.doc_id, 0) + 1
    assert max(per.values()) <= 2


def test_genre_scores_pick_the_right_genre(bank):
    scores = bank.genre_scores("The knight lifted the sword before the king and the dragon.")
    assert next(iter(scores)) == "heroic_fantasy"
    scores = bank.genre_scores("She warmed the kettle and sliced the bread and butter in the kitchen.")
    assert next(iter(scores)) == "literary"


def test_replacing_a_document_removes_old_passages_from_search(bank):
    bank.add_document("The Sword Road", "Test Author", "heroic_fantasy", KITCHEN_TEXT)
    hits = bank.search("sword dragon knight king", genres=["heroic_fantasy"], k=3)
    assert all("dragon" not in h.text for h in hits)


def test_empty_bank_returns_nothing(tmp_path):
    b = Bank(tmp_path / "empty.db")
    assert b.is_empty()
    assert b.search("anything at all", k=3) == []
    assert b.genre_scores("anything at all") == {}
