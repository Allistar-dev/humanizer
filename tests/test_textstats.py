from humanizer.textstats import (
    dialogue_share,
    fingerprint,
    keywords,
    longest_shared_run,
    split_sentences,
)


def test_sentence_split_dialogue_and_abbreviations():
    text = '"Come here!" Mara said. Mr. Smith left. J. R. R. Tolkien wrote it. "Go." He went.'
    assert split_sentences(text) == [
        '"Come here!" Mara said.',
        "Mr. Smith left.",
        "J. R. R. Tolkien wrote it.",
        '"Go."',
        "He went.",
    ]


def test_sentence_split_keeps_paragraphs_separate():
    assert split_sentences("One two.\n\nThree four.") == ["One two.", "Three four."]


def test_fingerprint_basic_values():
    fp = fingerprint('She ran. "No," he said. They waited in the long grass until the light went out of the sky.')
    assert fp["n_sentences"] == 3
    assert fp["short_rate"] > 0
    assert fp["dialogue_share"] > 0
    assert fp["said_share"] == 1.0


def test_dialogue_share_zero_without_quotes():
    assert dialogue_share("No speech here at all.") == 0.0


def test_keywords_skip_stopwords_and_rank_by_frequency():
    kw = keywords("The dragon burned the village. The dragon slept. A village burned.", 3)
    assert kw[0] == "dragon" or kw[0] == "village" or kw[0] == "burned"
    assert "the" not in kw


def test_longest_shared_run():
    a = "he walked down the long road to the old mill and stopped there"
    b = "later she walked down the long road to the old mill with a lantern"
    assert longest_shared_run(a, b, start_n=5) >= 8
    assert longest_shared_run("completely different words here now", b, start_n=5) == 0
