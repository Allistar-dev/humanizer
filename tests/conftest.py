from __future__ import annotations

import dataclasses
import random

import pytest

from humanizer.bank import Bank
from humanizer.config import load_settings
from humanizer.pipeline import Engine

AI_FANTASY = (
    "In the heart of the ancient forest, where the whispering trees stood as a testament to the passage of time, "
    "Elara felt a sudden shiver run down her spine. The air was thick with magic, and her heart pounded in her chest. "
    "It wasn't just fear; it was something deeper, something ancient. She took a deep breath, steeled herself, and "
    "stepped forward. Little did she know that her journey was only beginning.\n\n"
    "The shadows danced around her, creating a symphony of fear and wonder. Kael appeared at her side, his eyes "
    "gleaming with determination. \"We must go,\" he said softly, his voice barely above a whisper. \"The king's "
    "soldiers are closing in, and the sword of the old queen lies hidden in the temple beyond the river.\"\n\n"
    "Together, they ventured into the darkness, ready to face whatever awaited them. For in that moment, they "
    "understood: courage is not the absence of fear, but the triumph over it."
)

HUMAN_FANTASY = (
    "Maren cut the strap with her knife and let the pack fall. It landed in the mud with a sound like a dropped loaf. "
    "The horse had stopped a quarter mile back, and she did not blame it. Ahead the road went down between two walls "
    "of black rock, and at the bottom someone had lit a fire.\n\n"
    "She counted three men by their shadows. Four, when one of them stood up.\n\n"
    "\"You're late,\" the tall one said. He did not look at her. He was busy with the fire, feeding it sticks one at "
    "a time, as if the sticks were coins and he was short.\n\n"
    "\"There was a bridge out at Dunmoor.\"\n\n"
    "\"There's always a bridge out at Dunmoor.\" He laughed once, through his nose. \"Sit. You'll want to eat before "
    "I tell you what it costs.\""
)

# A clean rewrite of AI_FANTASY by hand, used as a stand-in for a good model reply.
GOOD_REWRITE = (
    "The forest was old and the trees stood close. Elara stopped at the edge of it and listened. Nothing moved, "
    "but the air smelled of struck flint, and her hands would not stay still on the strap of her bag. She counted "
    "the gaps between the trunks and found no path she liked.\n\n"
    "Kael came up beside her. \"We should go,\" he said, low. \"The king's soldiers are on the road behind us. "
    "Somebody told me the old queen's sword is in the temple past the river, if it's anywhere, and I'd like to be "
    "holding it before they find us.\"\n\n"
    "She nodded. They went in together, and the dark closed over the path behind them. Neither of them spoke "
    "again until the trees thinned and they heard the water."
)


def synth_text(nouns: list[str], verbs: list[str], places: list[str], paragraphs: int, seed: int = 1) -> str:
    rng = random.Random(seed)
    out = []
    for _ in range(paragraphs):
        sents = []
        for _ in range(9):
            n1, n2 = rng.sample(nouns, 2)
            v, p = rng.choice(verbs), rng.choice(places)
            sents.append(f"The {n1} {v} the {n2} beyond the {p}, and nobody spoke of it afterward.")
        out.append(" ".join(sents))
    return "\n\n".join(out)


FANTASY_TEXT = synth_text(
    ["sword", "king", "queen", "dragon", "knight", "temple", "banner", "soldier", "river", "shield"],
    ["lifted", "guarded", "buried", "carried", "broke", "followed"],
    ["forest", "mountain", "river", "castle", "temple"],
    14,
)
KITCHEN_TEXT = synth_text(
    ["spoon", "kettle", "bread", "butter", "pantry", "oven", "teapot", "cupboard", "apron", "table"],
    ["warmed", "stirred", "carried", "wiped", "sliced", "found"],
    ["kitchen", "pantry", "garden", "market", "cellar"],
    14,
    seed=2,
)
PLAY_TEXT = "\n\n".join(
    f"MACDUFF. The {w} is lost, my lord, and the night is long upon us, and I will not rest until the matter is "
    f"settled between us, though it cost me every friend I have in all this country, so help me heaven, and "
    f"so say all the others who stand with me here tonight, for the {w} must be found before the morning comes."
    for w in ("crown", "gate", "letter", "ring", "ship", "bridge", "key", "road")
)


@pytest.fixture()
def settings(tmp_path):
    s = load_settings()
    return dataclasses.replace(
        s, data_dir=tmp_path, raw_dir=tmp_path / "raw", db_path=tmp_path / "bank.db", api_key=None,
        api_token=None, allow_bank_write=False,
    )


@pytest.fixture()
def bank(settings):
    b = Bank(settings.db_path)
    b.add_document("The Sword Road", "Test Author", "heroic_fantasy", FANTASY_TEXT, license="test")
    b.add_document("Kitchen Days", "Test Author", "literary", KITCHEN_TEXT, license="test")
    b.add_document("Night Council", "Test Author", "dialogue_drama", PLAY_TEXT, kind="play", license="test")
    return b


@pytest.fixture()
def engine(settings, bank):
    return Engine(settings, bank, None)
