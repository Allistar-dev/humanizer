import json

from humanizer.tells import TellScanner, has_dash

from .conftest import AI_FANTASY, GOOD_REWRITE, HUMAN_FANTASY


def scanner(settings):
    return TellScanner(settings.lexicon_path)


def test_ai_text_scores_far_above_human_text(settings):
    sc = scanner(settings)
    ai = sc.scan(AI_FANTASY)
    human = sc.scan(HUMAN_FANTASY)
    assert ai["score"] > 60
    assert human["score"] < 25
    assert ai["score"] - human["score"] > 40


def test_expected_categories_are_found(settings):
    counts = scanner(settings).scan(AI_FANTASY)["counts"]
    for cat in ("negation_contrast", "announcer", "body_cliche", "phrase", "participial_tail", "stock_name"):
        assert counts.get(cat, 0) >= 1, cat


def test_good_rewrite_scores_low(settings):
    assert scanner(settings).scan(GOOD_REWRITE)["score"] < 20


def test_dashes_are_flagged(settings):
    text = "He ran \u2014 fast. She stayed \u2013 slow."
    rep = scanner(settings).scan(text)
    assert rep["counts"]["dash"] == 2
    assert has_dash(text)
    assert not has_dash("He ran, fast.")


def test_custom_lexicon_entries_are_used(settings, tmp_path):
    lex = json.loads(settings.lexicon_path.read_text(encoding="utf-8"))
    lex["strong_words"].append("zorblax")
    p = tmp_path / "lex.json"
    p.write_text(json.dumps(lex), encoding="utf-8")
    rep = TellScanner(p).scan("The zorblax hummed in the corner of the room all night.")
    assert rep["counts"].get("strong_word") == 1


def test_markup_and_narration_questions(settings):
    rep = scanner(settings).scan("**Chapter note** The door opened. What could it mean? She went in.")
    assert rep["counts"].get("markup", 0) >= 1
    assert rep["counts"].get("narration_question", 0) >= 1
