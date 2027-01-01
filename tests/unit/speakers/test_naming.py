"""Automatic naming v1 (2f+). Rules in raven/speakers/naming.py."""

import numpy as np

from raven.speakers.naming import (
    LabelInfo,
    Proposal,
    build_profiles,
    propose_names,
    score_naming,
    voice_match,
)

N = "Nikhil Kamath"


def vec(*xs):
    return [float(x) for x in xs]


def test_profiles_are_means_of_unit_vectors_and_skip_roles():
    p = build_profiles([(N, vec(2, 0)), (N, vec(0, 3)), ("Narrator", vec(1, 1))])
    assert set(p) == {N}
    assert np.allclose(p[N], np.array([1, 1]) / np.sqrt(2))


def test_voice_match_needs_a_threshold_and_a_clear_margin():
    profiles = build_profiles([(N, vec(1, 0, 0)), ("Guest", vec(0, 1, 0))])
    name, cosine = voice_match(vec(0.95, 0.1, 0), profiles)
    assert name == N and cosine > 0.99
    assert voice_match(vec(0.5, 0.5, 0.7), profiles) is None  # below the threshold
    close = build_profiles([(N, vec(1, 0)), ("Twin", vec(0.99, 0.14))])
    assert voice_match(vec(1, 0.07), close) is None  # two people too close to tell apart


def _labels():
    return [
        LabelInfo("SPEAKER_00", 600.0, vec(1, 0, 0), ["So tell me, Nikesh, ..."]),
        LabelInfo("SPEAKER_01", 3000.0, vec(0, 1, 0), ["I grew up in Ghaziabad ..."]),
        LabelInfo("SPEAKER_02", 30.0, vec(0, 0, 1), ["Welcome to People by WTF"]),
    ]


def test_voice_first_then_the_model_names_the_rest_from_the_video():
    profiles = build_profiles([(N, vec(1, 0, 0))])
    seen = {}

    def model(system, user):
        seen["user"] = user
        return {
            "SPEAKER_01": {"name": "Nikesh Arora", "confidence": 0.9},
            "SPEAKER_02": {"name": "Narrator", "confidence": 0.8},
        }

    got = propose_names(
        _labels(), profiles, "Nikhil Kamath x Nikesh Arora | People by WTF", "", [], model
    )
    assert got["SPEAKER_00"] == Proposal(N, "voice", 1.0)
    assert got["SPEAKER_01"] == Proposal("Nikesh Arora", "llm", 0.9)
    assert got["SPEAKER_02"] == Proposal("Narrator", "llm", 0.8)
    assert "SPEAKER_00" not in seen["user"]  # already named by voice: not asked
    assert "Nikhil Kamath x Nikesh Arora" in seen["user"]


def test_a_name_the_model_invents_is_rejected():
    # N2: a proposed name must appear in the title, description, chapters or the label's lines
    def model(system, user):
        return {"SPEAKER_01": {"name": "Sundar Pichai", "confidence": 0.95}}

    got = propose_names(_labels(), {}, "Nikhil Kamath x Nikesh Arora", "", [], model)
    assert "SPEAKER_01" not in got


def test_low_confidence_and_duplicate_names_stay_unknown():
    def model(system, user):
        return {
            "SPEAKER_00": {"name": "Nikesh Arora", "confidence": 0.6},  # below the bar
            "SPEAKER_01": {"name": "Nikesh Arora", "confidence": 0.9},
            "SPEAKER_02": {"name": "Nikesh Arora", "confidence": 0.85},  # name already taken
        }

    got = propose_names(_labels(), {}, "Nikhil Kamath x Nikesh Arora", "", [], model)
    assert got == {"SPEAKER_01": Proposal("Nikesh Arora", "llm", 0.9)}


def test_score_naming_weighs_by_speaking_time():
    truth = {"A": N, "B": "Guest", "C": "Other"}
    seconds = {"A": 100.0, "B": 50.0, "C": 10.0}
    proposals = {"A": Proposal(N, "voice", 0.9), "B": Proposal("Wrong", "llm", 0.8)}
    s = score_naming(proposals, truth, seconds)
    assert (s.right_seconds, s.wrong_seconds, s.unnamed_seconds) == (100.0, 50.0, 10.0)
    assert s.wrong_labels == [("B", "Guest", "Wrong", "llm")]


# --- N2b: titles that name companies, not people ---------------------------------------


def _company_episode():
    labels = [
        LabelInfo(
            "SPEAKER_01",
            900.0,
            None,
            ["We started in 2015 with nickel hydrogen ..."],
            addressed=["Jaap, how did EnerVenue start?"],
        ),
        LabelInfo(
            "SPEAKER_02",
            700.0,
            None,
            ["Sodium is cheap. Elon Musk once said batteries ..."],
            addressed=["And Mike, what about HiNa?"],
        ),
    ]
    opening = (
        "[Nikhil Kamath] Today I'm joined by Jaap Bouwer from EnerVenue and Mike Chen from HiNa."
    )
    return labels, opening


def test_people_named_in_the_opening_or_when_addressed_are_found_beyond_the_title():
    labels, opening = _company_episode()
    seen = {}

    def model(system, user):
        seen["system"], seen["user"] = system, user
        return {
            "SPEAKER_01": {"name": "Jaap Bouwer", "confidence": 0.9},
            "SPEAKER_02": {"name": "Mike Chen", "confidence": 0.85},
        }

    got = propose_names(labels, {}, "Batteries | EnerVenue x HiNa", "", [], model, opening)
    assert got == {
        "SPEAKER_01": Proposal("Jaap Bouwer", "llm", 0.9),
        "SPEAKER_02": Proposal("Mike Chen", "llm", 0.85),
    }
    assert "Jaap, how did EnerVenue start?" in seen["user"]  # addressed lines are shown
    assert opening in seen["user"]
    assert "company" in seen["system"].lower()  # titles may name companies, not people


def test_a_name_found_nowhere_near_the_voice_is_rejected():
    # grounding is per voice: title, description, chapters, the opening, its own lines and
    # what was said to it. A name from none of those is invented.
    labels, opening = _company_episode()

    def model(system, user):
        return {"SPEAKER_01": {"name": "Sundar Pichai", "confidence": 0.95}}

    got = propose_names(labels, {}, "Batteries | EnerVenue x HiNa", "", [], model, opening)
    assert got == {}


def test_every_part_of_a_name_must_be_grounded():
    labels, _ = _company_episode()

    def model(system, user):
        # "Jaap" is grounded (addressed line); "Jaap Smit" is not (Smit appears nowhere)
        return {"SPEAKER_01": {"name": "Jaap Smit", "confidence": 0.9}}

    assert propose_names(labels, {}, "EnerVenue x HiNa", "", [], model, "") == {}


def test_label_evidence_gives_first_and_longest_lines_what_was_said_to_it_and_the_opening():
    from raven.ingest.types import Segment
    from raven.speakers.naming import label_evidence
    from raven.speakers.turns import Turn

    segs = [
        Segment("Welcome. With me is Jaap from EnerVenue.", 0, 10),
        Segment("Jaap, how did it start?", 10, 5),
        Segment("Thanks. I'm Jaap Bouwer, I run EnerVenue.", 15, 10),
        Segment("Tell me more.", 25, 5),
        Segment("It is a long story about nickel hydrogen batteries " * 5, 30, 60),
    ]
    turns = [Turn(0, 15, "SPEAKER_00"), Turn(15, 25, "SPEAKER_01")]
    turns += [Turn(25, 30, "SPEAKER_00"), Turn(30, 90, "SPEAKER_01")]
    ev = label_evidence(segs, turns, names={"SPEAKER_00": N}, opening_seconds=20)

    assert ev.excerpts["SPEAKER_01"][0].startswith("Thanks. I'm Jaap Bouwer")  # first run first
    assert any("nickel hydrogen" in x for x in ev.excerpts["SPEAKER_01"])  # longest run too
    assert ev.addressed["SPEAKER_01"][0].endswith("Jaap, how did it start?")
    assert ev.opening.startswith("Speakers:")
    assert "[Nikhil Kamath] Welcome." in ev.opening  # named voices shown by name
    assert "nickel" not in ev.opening  # only the first opening_seconds


def test_a_name_is_grounded_as_a_phrase_not_word_by_word():
    from raven.speakers.naming import _grounded

    text = "With Bhakti Modi of Mamaearth and Kavya Goenka."
    assert _grounded("Bhakti Modi", text)
    assert not _grounded("Bhakti Goenka", text)  # first name of one guest + another's surname
    assert _grounded("Tang Kun", "So my name is Kun Tang.")  # either order


def test_a_hashtag_grounds_the_name_it_runs_together():
    from raven.speakers.naming import _grounded

    text = "#BryanJohnson - Founder & CEO of Blueprint"
    assert _grounded("Bryan Johnson", text)
    assert not _grounded("Bryan Adams", text)
    assert _grounded("Bryan Johnson", "Follow him: @bryanjohnson")  # a handle too
    assert not _grounded("Bryan Johnson", "#BryanJohnsonPodcast")  # a longer tag isn't him
    assert not _grounded("Ra Vi", "ravi is here")  # a plain word that happens to match isn't


def _linked_episode():
    from raven.ingest.types import Segment
    from raven.speakers.turns import Turn

    segs = [
        Segment("Thank you both, Tang and Henning, for doing this.", 0, 5),
        Segment("Would you like to go next, Tang?", 5, 5),
        Segment("So my name is Kun Tang.", 10, 10),
        Segment("So that's Henning's bet.", 20, 5),
        Segment("Yes, sodium is cheaper.", 25, 10),
        Segment("Henning, would you like to try?", 35, 5),
        Segment("Sure. Nickel hydrogen lasts 30,000 cycles.", 40, 20),
    ]
    turns = [Turn(0, 10, "SPEAKER_00"), Turn(10, 20, "SPEAKER_01"), Turn(20, 25, "SPEAKER_00")]
    turns += [Turn(25, 35, "SPEAKER_01"), Turn(35, 40, "SPEAKER_00"), Turn(40, 60, "SPEAKER_02")]
    return segs, turns


def test_voice_links_come_from_self_intros_hand_offs_and_chapters():
    from raven.speakers.naming import is_linked, label_evidence

    segs, turns = _linked_episode()
    chapters = [{"start": 40.0, "end": 60.0, "title": "Henning Rath on nickel"}]
    ev = label_evidence(segs, turns, chapters=chapters)

    assert ev.links["SPEAKER_01"]["tang"] == 2  # "go next, Tang?" + "my name is Kun Tang"
    assert "henning" not in ev.links["SPEAKER_01"]  # "Henning's bet" isn't said to it
    assert ev.links["SPEAKER_02"]["henning"] == 2  # "Henning, would you ..." + the chapter
    assert is_linked("Tang Kun", "SPEAKER_01", ev.links)
    assert is_linked("Henning Rath", "SPEAKER_02", ev.links)
    assert not is_linked("Henning Rath", "SPEAKER_01", ev.links)  # swapped
    assert not is_linked("Yann LeCun", "SPEAKER_02", ev.links)  # nothing ties it


def test_a_tie_between_two_voices_is_not_a_link():
    from raven.speakers.naming import is_linked

    links = {"SPEAKER_01": {"henning": 1}, "SPEAKER_02": {"henning": 1}}
    assert not is_linked("Henning Rath", "SPEAKER_02", links)


def test_an_unlinked_llm_name_is_a_suggestion_scored_as_unnamed():
    labels = [
        LabelInfo("SPEAKER_00", 100.0, vec(1, 0), ["We need open models."]),
        LabelInfo("SPEAKER_01", 100.0, vec(0, 1), ["Mars by 2030."]),  # a compilation
    ]

    def model(system, user):
        return {"SPEAKER_00": {"name": "Ajay Banga", "confidence": 0.9}}

    desc = "With Ajay Banga, Yann LeCun and Elon Musk."
    got = propose_names(labels, {}, "AI special", desc, [], model, "", links={})
    assert got["SPEAKER_00"] == Proposal("Ajay Banga", "llm", 0.9, linked=False)
    assert propose_names(labels, {}, "AI special", desc, [], model, "")["SPEAKER_00"].linked

    s = score_naming(got, {"SPEAKER_00": "Yann LeCun"}, {"SPEAKER_00": 100.0})
    assert s.as_dict()["unnamed"] == 1.0 and s.wrong_labels == []
    assert s.to_check == [("SPEAKER_00", "Yann LeCun", "Ajay Banga", False)]


def test_the_only_guest_left_to_name_needs_no_link():
    profiles = build_profiles([(N, vec(1, 0, 0))])

    def model(system, user):
        return {
            "SPEAKER_01": {"name": "Nikesh Arora", "confidence": 0.9},
            "SPEAKER_02": {"name": "Narrator", "confidence": 0.8},
        }

    got = propose_names(_labels(), profiles, "Nikhil Kamath x Nikesh Arora", "", [], model, "", {})
    assert got["SPEAKER_01"].linked  # host by voice, narrator a role: one guest left


def test_self_intro_needs_a_capitalised_name():
    from raven.ingest.types import Segment
    from raven.speakers.naming import label_evidence
    from raven.speakers.turns import Turn

    segs = [Segment("hi my name is what should I", 0, 5), Segment("I am Tanmay Bhat", 5, 5)]
    ev = label_evidence(segs, [Turn(0, 10, "SPEAKER_00")])
    assert ev.links["SPEAKER_00"] == {"tanmay": 1, "bhat": 1}  # not "what", "should"


def test_voices_already_named_dont_compete_for_a_link():
    profiles = build_profiles([(N, vec(1, 0, 0))])
    labels = [
        LabelInfo("SPEAKER_03", 2500.0, vec(1, 0, 0), ["we should all welcome Varun"]),
        LabelInfo("SPEAKER_05", 3100.0, vec(0, 1, 0), ["I run a company called Scenes"]),
        LabelInfo("SPEAKER_01", 1000.0, vec(0, 0, 1), ["we use it within Dailyhunt"]),
    ]
    links = {"SPEAKER_03": {"varun": 1}, "SPEAKER_05": {"varun": 1}}

    def model(system, user):
        return {"SPEAKER_05": {"name": "Varun Mayya", "confidence": 1.0}}

    got = propose_names(labels, profiles, "w/ Nikhil, Varun Mayya, Umang", "", [], model, "", links)
    assert got["SPEAKER_03"].name == N  # by voice
    assert got["SPEAKER_05"].linked  # the host's voice doesn't make it a tie


def test_one_person_can_own_two_labels_when_each_matches_their_profile():
    # N5: pyannote split Raj Shamani by recording setup (to camera vs to his guest)
    profiles = build_profiles([("Raj Shamani", vec(1, 0, 0)), ("Bhavesh Jain", vec(0, 1, 0))])
    labels = [
        LabelInfo("SPEAKER_01", 77.0, vec(0.97, 0.1, 0.0), ["Hi, I'm Raj Shamani."]),
        LabelInfo("SPEAKER_02", 686.0, vec(0.95, 0.0, 0.2), ["So what's a credit score?"]),
        LabelInfo("SPEAKER_00", 2416.0, vec(0.4, 0.6, 0.6), ["It's a number lenders use."]),
    ]
    got = propose_names(labels, profiles, "", "", [], None)
    assert {lab: p.name for lab, p in got.items()} == {
        "SPEAKER_01": "Raj Shamani",
        "SPEAKER_02": "Raj Shamani",
    }  # SPEAKER_00 is close to nobody: left for the LLM
