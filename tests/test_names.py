from humanizer import cli
from humanizer.llm import ScriptedLLM
from humanizer.names import (
    book_names,
    check_names,
    describe_lost,
    find_names,
    names_for_prompt,
    protected_names,
    required_count,
)
from humanizer.pipeline import Engine, Options
from humanizer.prompts import build_user_message

STORY = (
    "Around him the great hall of the Luminary Order's academy rose to dark timber beams. Kael Thorne stood very "
    "still. The Luminary Order had never opened its gates to a boy from Valdris. Behind the dais, Master Orren "
    "watched from the Hall of Mirrors and said nothing, and Kael waited for him to speak."
)
# The academy's name and the hall's name are gone. "Luminary" and "Order" would still pass a word-by-word check
# if they showed up anywhere else in the text.
LOSSY = (
    "Above him the great hall's dark beams went up into shadow. Kael Thorne stood still. The Luminary Order "
    "had never opened its gates to a boy from Valdris. Behind the dais, Master Orren watched from the hall and "
    "said nothing, and Kael waited for him to speak."
)
KEPT = (
    "Above him the great hall of the Luminary Order's academy went up into shadow. Kael Thorne stood still. The "
    "Luminary Order had never opened its gates to a boy from Valdris. Behind the dais, Master Orren watched from "
    "the Hall of Mirrors and said nothing, and Kael waited for him to speak."
)


def test_finds_single_and_multi_word_names():
    names = find_names(STORY)
    for expected in ("Luminary Order", "Kael Thorne", "Master Orren", "Hall of Mirrors", "Valdris", "Kael", "Orren"):
        assert expected in names, expected
    assert names["Luminary Order"] == 2 and names["Kael"] == 2
    assert "Around" not in names and "The" not in names


def test_a_dropped_name_is_caught_even_when_its_words_appear_elsewhere():
    lost = {item["name"]: item for item in check_names(STORY, LOSSY)}
    assert "Luminary Order" in lost and lost["Luminary Order"]["in_input"] == 2 and lost["Luminary Order"]["found"] == 1
    assert "Hall of Mirrors" in lost
    assert "academy" in lost["Luminary Order"]["example"]
    assert check_names(STORY, KEPT) == []


def test_possessive_and_plain_forms_count_the_same():
    assert check_names("The Luminary Order's gates were shut.", "The gates of the Luminary Order were shut.") == []
    assert check_names("Valdris's gates were shut.", "The gates of Valdris were shut.") == []


def test_a_name_at_the_start_of_a_sentence_counts_when_it_is_used_elsewhere():
    text = "Maren waited by the gate. Later she saw Maren again."
    assert find_names(text)["Maren"] == 2
    assert [i["name"] for i in check_names(text, "She waited by the gate and saw her again.")] == ["Maren"]


def test_known_names_protect_a_name_that_only_starts_sentences():
    text = "Orren waited by the gate. Orren looked up."
    assert "Orren" not in find_names(text)
    assert "Orren" in find_names(text, known=["Orren"])
    assert book_names("Orren waited. The road was long. She asked Orren to stay.") == ["Orren"]


def test_words_that_only_start_sentences_are_not_names():
    text = "Quickly Kael ran to the gate. Suddenly the bell rang. Then Kael stopped. He waited. Kael breathed out."
    names = find_names(text)
    assert "Kael" in names and "Quickly" not in names and "Suddenly" not in names and "Then" not in names
    assert not any(" " in n for n in names)


def test_common_words_that_are_also_capitalised_names_are_not_required():
    # "order" is an ordinary word here, so the single word "Order" is not demanded, but the full name is.
    text = "She kept the books in order. The Luminary Order met at dawn."
    names = find_names(text)
    assert "Order" not in names and "Luminary Order" in names


def test_all_caps_cues_are_ignored():
    names = find_names("INT. HALL - DAY\n\nKAEL\nWe go now.\n\nKael looked at Maren and Maren nodded.")
    assert "KAEL" not in names and "INT" not in names and "Maren" in names


def test_frequent_names_may_lose_a_few_uses_but_rare_names_may_not():
    assert required_count(1) == 1 and required_count(6) == 6
    assert required_count(20) == 17
    text = " ".join("She saw Kael sit and Maren stand by the wall." for _ in range(10))
    assert check_names(text, text.replace("Kael", "he", 1)) == []
    assert any(i["name"] == "Kael" for i in check_names(text, text.replace("Kael", "he", 3)))
    rare = "She saw Kael sit. Then she saw Kael stand. Last she saw Kael leave."
    assert [i["name"] for i in check_names(rare, rare.replace("Kael", "him", 1))] == ["Kael"]


def test_skip_lets_stock_names_change():
    text = "Elara met Kael at the ford. Elara waved, and Kael waved back."
    assert check_names(text, "Mira met Tomas at the ford. Mira waved, and Tomas waved back.", known=["Elara", "Kael"])
    assert check_names(text, "Mira met Tomas at the ford.", known=["Elara", "Kael"], skip=["Elara", "Kael"]) == []


def test_description_names_the_lost_name_and_shows_the_input_sentence():
    msg = describe_lost(check_names(STORY, LOSSY))
    assert '"Luminary Order" is used 2 times' in msg and "academy" in msg and "Put each name back" in msg


def test_prompt_list_puts_multi_word_names_first_and_skips_repeats():
    listed = names_for_prompt(protected_names(STORY))
    assert listed[:3] == ["Hall of Mirrors", "Kael Thorne", "Luminary Order"] or listed.index("Luminary Order") < 3
    assert "Luminary" not in listed and "Orren" not in listed and "Valdris" in listed and "Master Orren" in listed


def test_prompt_carries_the_names_to_keep(engine):
    res = engine.humanize(STORY, Options(dry_run=True, k=0))
    block = res["prompt"]["user"].split("<names_to_keep>")[1].split("</names_to_keep>")[0]
    assert "Luminary Order" in block and "Hall of Mirrors" in block and "description" in block
    plain = build_user_message(STORY, "storytelling", "plain", "medium", {"advice": [], "structural_notes": []}, {"rows": []}, [])
    assert "<names_to_keep>" not in plain


def test_the_pipeline_retries_until_the_names_are_back(settings, bank):
    llm = ScriptedLLM([LOSSY, KEPT])
    eng = Engine(settings, bank, llm)
    res = eng.humanize(STORY, Options(k=0, attempts=3))
    assert res["attempts"] == 2 and res["output"] == KEPT
    retry = llm.calls[1]["messages"][-1]["content"]
    assert "Luminary Order" in retry and "Hall of Mirrors" in retry and "academy" in retry
    names_check = next(c for c in res["checks"] if c["name"] == "names_kept")
    assert names_check["ok"] and names_check["lost"] == []


def test_the_pipeline_reports_names_it_could_not_restore(settings, bank):
    eng = Engine(settings, bank, ScriptedLLM([LOSSY]))
    res = eng.humanize(STORY, Options(k=0, attempts=2))
    check = next(c for c in res["checks"] if c["name"] == "names_kept")
    assert not check["ok"] and "Luminary Order" in {i["name"] for i in check["lost"]}


def test_book_command_names_the_missing_names(settings, bank, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    monkeypatch.setattr(cli, "_engine", lambda with_llm=True: Engine(settings, bank, ScriptedLLM([LOSSY]) if with_llm else None))
    src = tmp_path / "story.txt"
    src.write_text("Chapter 1\n\n" + STORY + "\n\n" + STORY, encoding="utf-8")
    code = cli.main(["book", str(src), str(tmp_path / "out.txt"), "--work-dir", str(tmp_path / "job"), "--attempts", "1"])
    out = capsys.readouterr().out
    assert code == 0 and "missing names" in out.lower() and "Luminary Order" in out
