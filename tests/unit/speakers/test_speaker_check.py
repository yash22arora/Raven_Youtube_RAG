"""The speaker check's guesses and clips (no database)."""

from raven.speakers.naming import SUGGEST_PROMPT, LabelInfo, suggest_names
from raven.speakers.pipeline import voice_clip
from raven.speakers.turns import Turn

TITLE = 'WTF Is "Don\'t Die"? | Nikhil Kamath'
DESCRIPTION = (
    "Guests: Nithin Kamath, Bryan Johnson (founder of Blueprint), Prashanth Prakash and "
    "Jitendra Chouksey."
)
VOICES = [LabelInfo("SPEAKER_00", 591, None, [], []), LabelInfo("SPEAKER_02", 131, None, [], [])]


def model_saying(answer):
    seen = []

    def model(system, user):
        seen.append((system, user))
        return answer

    model.seen = seen
    return model


def test_guesses_grounded_in_the_metadata_are_kept_with_their_reason():
    model = model_saying(
        {
            "people": ["Nithin Kamath", "Bryan Johnson", "Elon Musk", "Nikhil Kamath"],
            "voices": {
                "SPEAKER_00": {"name": "Bryan Johnson", "reason": "Speaks 64%; Don't Die is his."},
                "SPEAKER_02": {"name": "Elon Musk", "reason": "Just a hunch."},
            },
        }
    )
    people, guesses = suggest_names(VOICES, TITLE, DESCRIPTION, [], model)
    assert people == ["Nithin Kamath", "Bryan Johnson", "Nikhil Kamath"]  # Musk isn't in it
    assert {k: (g.name, g.reason) for k, g in guesses.items()} == {
        "SPEAKER_00": ("Bryan Johnson", "Speaks 64%; Don't Die is his.")
    }
    assert model.seen[0][0] == SUGGEST_PROMPT


def test_the_prompt_leaves_out_how_long_a_voice_speaks_and_says_not_to_use_it():
    model = model_saying({"voices": {}})
    voices = [LabelInfo("SPEAKER_00", 591, None, ["I started Blueprint"], ["Tell us about it"])]
    suggest_names(voices, TITLE, DESCRIPTION, [], model)
    system, user = model.seen[0]
    assert "SPEAKER_00:" in user and "591" not in user and "%" not in user
    assert "- said: I started Blueprint" in user
    assert "says nothing about who it is" in system
    assert "speaks most" not in system


def test_a_name_already_on_a_voice_or_guessed_twice_is_not_offered_again():
    model = model_saying(
        {
            "voices": {
                "SPEAKER_00": {"name": "Bryan Johnson", "reason": "a"},
                "SPEAKER_02": {"name": "bryan johnson", "reason": "b"},
                "SPEAKER_03": {"name": "Nithin Kamath", "reason": "not asked about"},
            }
        }
    )
    _, guesses = suggest_names(VOICES, TITLE, DESCRIPTION, [], model, taken=["Nikhil Kamath"])
    assert {k: (g.name, g.reason) for k, g in guesses.items()} == {
        "SPEAKER_00": ("Bryan Johnson", "a")
    }
    assert "Already named in this video (not these): Nikhil Kamath" in model.seen[0][1]
    _, none = suggest_names(
        VOICES[:1],
        TITLE,
        DESCRIPTION,
        [],
        model_saying({"voices": {"SPEAKER_00": {"name": "Nikhil Kamath", "reason": "x"}}}),
        taken=["Nikhil Kamath"],
    )
    assert none == {}


def test_roles_nulls_and_junk_give_nothing():
    for answer in (
        {"voices": {"SPEAKER_00": {"name": "Narrator", "reason": "voice-over"}}},
        {"voices": {"SPEAKER_00": {"name": None, "reason": "no idea"}}},
        {"voices": "nope", "people": "nope"},
        ["not", "a", "dict"],
    ):
        assert suggest_names(VOICES, TITLE, DESCRIPTION, [], model_saying(answer)) == ([], {})


def test_the_clip_is_a_few_seconds_of_the_longest_turn_after_a_lead_in():
    turns = [
        Turn(0.0, 30.0, "SPEAKER_00"),
        Turn(30.0, 35.0, "SPEAKER_01"),
        Turn(35.0, 100.0, "SPEAKER_00"),
    ]
    assert voice_clip(turns, "SPEAKER_00") == (36.5, 44.5)
    assert voice_clip(turns, "SPEAKER_01") == (30.0, 35.0)  # short: all of it
    assert voice_clip(turns, "SPEAKER_09") is None


def test_a_guess_carries_its_confidence_and_whether_the_details_name_it():
    model = model_saying(
        {
            "voices": {
                "SPEAKER_00": {"name": "Bryan Johnson", "reason": "r", "confidence": 0.9},
                "SPEAKER_02": {"name": "Rahul Rao", "reason": "r", "confidence": "high"},
            }
        }
    )
    _, guesses = suggest_names(
        VOICES, TITLE, DESCRIPTION, [], model, opening="Welcome, Rahul Rao, to the show."
    )
    assert guesses["SPEAKER_00"].confidence == 0.9 and guesses["SPEAKER_00"].in_metadata
    rahul = guesses["SPEAKER_02"]  # named only in the opening lines; junk confidence -> 0
    assert (rahul.confidence, rahul.in_metadata) == (0.0, False)
