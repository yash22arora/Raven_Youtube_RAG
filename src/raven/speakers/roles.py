"""2g: a role for every voice of a video, with how sure we are and the signal that decided it.

Roles: host / co-host / guest / role_voice / none / unknown. Rules, first match wins:

G1 none: a non-speech label (X1: crosstalk, music). Signal `non_speech`.
G2 role_voice: the voice's name is a role (Narrator, AI Narrator). Signal `name`.
G3 registry: the voice is a person listed for this channel in `channel_hosts`, as host or
   co-host. Confidence = the name's attribution (verified 1.0, probable: its confidence).
   Signal `registry`.
G4 hand-offs (only if no registry host is in the video): the voice that hands the floor over
   most is the host when its share of all hand-offs is at least HOST_MIN_SHARE and at least
   HOST_MIN_RATIO times the runner-up's. Confidence = its share. Signal `handoffs`.
   A hand-off: a run answered by another voice for at least 10 s and twice as long (R4).
G4b same person: another label carrying a host's (or co-host's) name gets that role. Signal
   `same_person` (one person split into two labels by recording setup; naming Exp 5).
G5 guest: every other speech voice, once the video has a host, with at least GUEST_MIN_SHARE of
   the speaking time (a clip or a sting below that stays unknown). Signal `not_host`.
G6 unknown: everything else, including every voice of a video with no clear host. Unknown beats
   wrong: a co-hosted show without a registry entry gets no host rather than a guessed one.

Co-hosts are only ever named by the registry: on six Nikhil Kamath episodes behaviour can find
one host per episode, but there is no co-hosted show to learn a co-host signal from yet.
Recurrence across a channel's episodes (planned) is left for when channels have enough
diarized episodes. Thresholds come from questions Exp 10 (6 episodes); re-check them on
non-Nikhil shows.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from raven.speakers.exchanges import HANDOFF_MIN_SECONDS, is_role, speaker_runs
from raven.speakers.turns import Turn

HOST_MIN_SHARE = 0.35
HOST_MIN_RATIO = 2.0
GUEST_MIN_SHARE = 0.03
ROLES = ("host", "co-host", "guest", "role_voice", "none", "unknown")


@dataclass(frozen=True)
class VoiceStats:
    label: str
    seconds: float
    share: float  # of all speech time in the video
    handoffs: int
    handoff_share: float  # of all hand-offs in the video


@dataclass(frozen=True)
class Role:
    role: str
    confidence: float | None
    signal: str


def voice_stats(turns: Sequence[Turn]) -> dict[str, VoiceStats]:
    """Per label, from smoothed speech turns (non-speech labels already dropped)."""
    runs = speaker_runs(turns)
    people = [r for r in runs if r is not None]
    seconds: dict[str, float] = {}
    handoffs: dict[str, int] = {}
    for r in people:
        seconds[r.speaker] = seconds.get(r.speaker, 0.0) + (r.end - r.start)
        handoffs.setdefault(r.speaker, 0)
    for a, b in zip(runs, runs[1:], strict=False):
        if a is None or b is None or a.speaker == b.speaker:
            continue
        answered = b.end - b.start
        if answered >= HANDOFF_MIN_SECONDS and answered >= 2 * (a.end - a.start):
            handoffs[a.speaker] += 1
    total = sum(seconds.values()) or 1.0
    all_handoffs = sum(handoffs.values()) or 1
    return {
        lab: VoiceStats(lab, sec, sec / total, handoffs[lab], handoffs[lab] / all_handoffs)
        for lab, sec in seconds.items()
    }


def behaviour_host(stats: Mapping[str, VoiceStats]) -> str | None:
    """G4: the label that clearly hands the floor over most, else None."""
    ranked = sorted(stats.values(), key=lambda s: (-s.handoff_share, s.label))
    if not ranked or ranked[0].handoff_share < HOST_MIN_SHARE:
        return None
    runner_up = ranked[1].handoff_share if len(ranked) > 1 else 0.0
    if runner_up and ranked[0].handoff_share < HOST_MIN_RATIO * runner_up:
        return None
    return ranked[0].label


def assign_roles(
    labels: Iterable[str],
    stats: Mapping[str, VoiceStats],
    names: Mapping[str, str],
    name_confidence: Mapping[str, float],
    registry: Mapping[str, str],
    non_speech: Iterable[str] = (),
) -> dict[str, Role]:
    """G1-G6 for every label of one video.

    `names`: label -> person name for named voices (probable or verified). `name_confidence`:
    label -> how sure that name is. `registry`: person name -> host / co-host for the channel.
    """
    noise = set(non_speech)
    out: dict[str, Role] = {}
    for lab in labels:
        name = names.get(lab)
        if lab in noise:
            out[lab] = Role("none", None, "non_speech")
        elif name and is_role(name):
            out[lab] = Role("role_voice", name_confidence.get(lab), "name")
        elif name and name in registry:
            out[lab] = Role(registry[name], name_confidence.get(lab), "registry")
    has_host = any(r.role == "host" for r in out.values())
    if not has_host:
        candidates = {lab: s for lab, s in stats.items() if lab not in out}
        host = behaviour_host(candidates)
        if host is not None:
            out[host] = Role("host", round(stats[host].handoff_share, 3), "handoffs")
            has_host = True
    # G4b: a second label of the host's own person (split by recording setup) is the host too
    leads = {
        names[lab]: r for lab, r in out.items() if r.role in ("host", "co-host") and lab in names
    }
    for lab in labels:
        if lab not in out and names.get(lab) in leads:
            lead = leads[names[lab]]
            out[lab] = Role(lead.role, name_confidence.get(lab), "same_person")
    for lab in labels:
        if lab in out:
            continue
        s = stats.get(lab)
        if has_host and s is not None and s.share >= GUEST_MIN_SHARE:
            out[lab] = Role("guest", None, "not_host")
        else:
            out[lab] = Role("unknown", None, "none")
    return out
