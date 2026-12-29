"""2g roles G1-G6 (raven.speakers.roles)."""

from raven.speakers.roles import Role, VoiceStats, assign_roles, behaviour_host, voice_stats
from raven.speakers.turns import Turn


def stats(**shares):
    """label=(speaking share, hand-off share)"""
    return {k: VoiceStats(k, 100 * s, s, int(100 * h), h) for k, (s, h) in shares.items()}


def test_voice_stats_counts_handoffs_answered_long_and_twice_as_long():
    turns = [Turn(0, 5, "H"), Turn(5, 30, "G"), Turn(30, 33, "H"), Turn(33, 38, "G")]
    got = voice_stats(turns)
    assert got["H"].handoffs == 1  # 0-5 answered 25 s; 30-33 answered only 5 s
    assert got["G"].handoffs == 0
    assert got["H"].handoff_share == 1.0
    assert round(got["G"].share, 3) == round(30 / 38, 3)


def test_behaviour_host_needs_a_clear_lead():
    assert behaviour_host(stats(A=(0.2, 0.6), B=(0.8, 0.2))) == "A"
    assert behaviour_host(stats(A=(0.5, 0.45), B=(0.5, 0.4))) is None  # co-hosts: no guess
    assert behaviour_host(stats(A=(0.5, 0.3), B=(0.5, 0.1))) is None  # under 0.35
    assert behaviour_host({}) is None


def test_roles_in_order_non_speech_role_name_registry_handoffs_guest():
    st = stats(S0=(0.15, 0.85), S1=(0.8, 0.1), S2=(0.03, 0.05), S3=(0.01, 0.0), S4=(0.01, 0.0))
    names = {"S0": "Nikhil Kamath", "S1": "Nikesh Arora", "S2": "Narrator"}
    got = assign_roles(["S0", "S1", "S2", "S3", "S4"], st, names, {"S0": 1.0}, {}, ["S4"])
    assert got["S0"] == Role("host", 0.85, "handoffs")
    assert got["S1"] == Role("guest", None, "not_host")
    assert got["S2"].role == "role_voice"
    assert got["S3"] == Role("unknown", None, "none")  # 1% of the speech: a clip, not a guest
    assert got["S4"] == Role("none", None, "non_speech")


def test_the_registry_wins_and_names_co_hosts():
    st = stats(A=(0.4, 0.2), B=(0.3, 0.7), C=(0.3, 0.1))  # B hands over most
    names = {"A": "Ana", "B": "Bo", "C": "Cy"}
    reg = {"Ana": "host", "Cy": "co-host"}
    got = assign_roles(["A", "B", "C"], st, names, {"A": 1.0, "C": 0.8}, reg)
    assert got["A"] == Role("host", 1.0, "registry")
    assert got["C"] == Role("co-host", 0.8, "registry")
    assert got["B"].role == "guest"  # behaviour never overrides a registry host


def test_no_clear_host_means_nobody_is_a_guest_either():
    got = assign_roles(["A", "B"], stats(A=(0.5, 0.5), B=(0.5, 0.5)), {}, {}, {})
    assert {r.role for r in got.values()} == {"unknown"}


def test_a_second_label_of_the_host_is_the_host_too():
    st = stats(A=(0.02, 0.0), B=(0.2, 0.8), C=(0.78, 0.2))  # A: Raj to camera, B: Raj to guest
    names = {"A": "Raj Shamani", "B": "Raj Shamani", "C": "Bhavesh Jain"}
    got = assign_roles(["A", "B", "C"], st, names, {"A": 1.0, "B": 1.0, "C": 1.0}, {})
    assert got["B"] == Role("host", 0.8, "handoffs")
    assert got["A"] == Role("host", 1.0, "same_person")  # 2% of the speech, still the host
    assert got["C"].role == "guest"
