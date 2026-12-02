import pytest

from humanizer.llm import ScriptedLLM
from humanizer.pipeline import Engine, Options, strip_dashes

from .conftest import AI_FANTASY, FANTASY_TEXT, GOOD_REWRITE


def make(settings, bank, replies):
    llm = ScriptedLLM(replies)
    return Engine(settings, bank, llm), llm


def test_detect_modes(engine):
    assert engine.detect_mode("INT. KITCHEN - NIGHT\n\nMARA\nWe leave at dawn.") == "screenplay"
    assert engine.detect_mode(AI_FANTASY) == "heroic_fantasy"
    assert engine.detect_mode('"Where were you?" she asked. He shrugged and put the keys down.') == "storytelling"
    assert engine.detect_mode("Quarterly revenue grew because the product line widened.") == "general"


def test_dry_run_builds_prompt_without_calling_a_model(engine):
    res = engine.humanize(AI_FANTASY, Options(dry_run=True, profile="plain"))
    assert res["status"] == "prompt_only" and res["output"] is None
    assert "Profile: plain" in res["prompt"]["system"]
    user = res["prompt"]["user"]
    for tag in ("<exemplars>", "<input_text>", "<task>", "<tell_report>", "<style_measurements>"):
        assert tag in user
    keep = user.split("<names_to_keep>")[1].split("</names_to_keep>")[0]
    assert "Elara" in keep and "Kael" in keep
    assert res["exemplars"]


def test_good_rewrite_passes_checks_and_lowers_score(settings, bank):
    eng, llm = make(settings, bank, [GOOD_REWRITE])
    res = eng.humanize(AI_FANTASY, Options(strength="medium"))
    assert res["status"] == "rewritten" and res["attempts"] == 1
    assert res["after"]["score"] < res["before"]["score"] - 40
    assert all(c["ok"] for c in res["checks"] if c["severity"] == "fail")
    assert llm.calls[0]["messages"][0]["role"] == "user"


def test_failed_checks_trigger_one_retry_with_feedback(settings, bank):
    bad = "Here is the rewritten text:\n\nElara stopped \u2014 she listened. Kael came up beside her."
    eng, llm = make(settings, bank, [bad, GOOD_REWRITE])
    res = eng.humanize(AI_FANTASY, Options(attempts=2))
    assert res["attempts"] == 2
    assert res["output"] == GOOD_REWRITE
    followup = llm.calls[1]["messages"][-1]["content"]
    assert "failed these checks" in followup and "dash" in followup.lower()


def test_dashes_are_always_removed_even_if_the_model_keeps_adding_them(settings, bank):
    dashed = GOOD_REWRITE.replace("Kael came up beside her.", "Kael came up beside her \u2014 quietly.")
    eng, _ = make(settings, bank, [dashed])
    res = eng.humanize(AI_FANTASY, Options(attempts=2))
    assert "\u2014" not in res["output"] and "\u2013" not in res["output"]
    assert any(c["name"] == "no_dashes" and c["ok"] for c in res["checks"])


def test_copying_an_exemplar_is_flagged(settings, bank):
    eng, _ = make(settings, bank, [GOOD_REWRITE])
    hit = eng.find_exemplars(AI_FANTASY, "heroic_fantasy", 3)[0]
    copied = GOOD_REWRITE + "\n\n" + " ".join(hit.text.split()[:12])
    checks = eng.run_checks(AI_FANTASY, copied, [hit], eng.scanner.scan(AI_FANTASY), Options())
    assert any(c["name"] == "no_copying" and not c["ok"] for c in checks)


def test_missing_names_are_flagged(settings, bank):
    eng, _ = make(settings, bank, [GOOD_REWRITE])
    renamed = GOOD_REWRITE.replace("Elara", "Maren").replace("Kael", "Tomas")
    checks = eng.run_checks(AI_FANTASY, renamed, [], eng.scanner.scan(AI_FANTASY), Options())
    assert any(c["name"] == "names_kept" and not c["ok"] for c in checks)
    ok = eng.run_checks(AI_FANTASY, renamed, [], eng.scanner.scan(AI_FANTASY), Options(rename_stock_names=True))
    assert next(c for c in ok if c["name"] == "names_kept")["ok"]  # stock names are no longer required


def test_length_check(settings, bank):
    eng, _ = make(settings, bank, [GOOD_REWRITE])
    checks = eng.run_checks(AI_FANTASY, "Too short.", [], eng.scanner.scan(AI_FANTASY), Options())
    assert any(c["name"] == "length" and not c["ok"] for c in checks)


def test_options_are_validated(engine):
    with pytest.raises(ValueError):
        engine.humanize(AI_FANTASY, Options(mode="nope"))
    with pytest.raises(ValueError):
        engine.humanize("   ")


def test_works_with_an_empty_bank(settings, tmp_path):
    from humanizer.bank import Bank

    eng = Engine(settings, Bank(tmp_path / "empty.db"), ScriptedLLM([GOOD_REWRITE]))
    res = eng.humanize(AI_FANTASY)
    assert res["status"] == "rewritten" and res["exemplars"] == []


def test_strip_dashes_helper():
    assert strip_dashes("one \u2014 two\u2013three") == "one, two, three"
    assert strip_dashes('"No\u2014" he said.') == '"No" he said.'


def test_exemplar_retrieval_uses_the_text_vocabulary(engine):
    hits = engine.find_exemplars("The knight and the king carried the sword to the temple.", "heroic_fantasy", 3)
    assert hits and hits[0].title == "The Sword Road"
    assert FANTASY_TEXT[:20]
