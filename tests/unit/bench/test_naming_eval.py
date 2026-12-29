import json

from raven.bench.naming import evaluate_naming, render_markdown

N = "Nikhil Kamath"


def _export(tmp_path, vid, guest, guest_vec):
    turns = [
        {"start": 0, "end": 10, "label": "SPEAKER_00"},
        {"start": 10, "end": 60, "label": "SPEAKER_01"},
    ]
    data = {
        "video_id": vid,
        "title": f"{N} x {guest}",
        "turns_raw": turns,
        "chapters": [],
        "speakers": [
            {
                "label": "SPEAKER_00",
                "name": N,
                "attribution": "verified",
                "method": "manual",
                "confidence": 1.0,
                "speaking_seconds": 10.0,
                "embedding": [1.0, 0.0, 0.0],
            },
            {
                "label": "SPEAKER_01",
                "name": guest,
                "attribution": "verified",
                "method": "manual",
                "confidence": 1.0,
                "speaking_seconds": 50.0,
                "embedding": guest_vec,
            },
        ],
    }
    (tmp_path / "turns").mkdir(exist_ok=True)
    (tmp_path / "turns" / f"{vid}.turns.json").write_text(json.dumps(data))
    (tmp_path / "raw").mkdir(exist_ok=True)
    segs = [
        {"text": "Welcome, tell me about you.", "start": 0, "duration": 10},
        {"text": "I grew up in Ghaziabad.", "start": 10, "duration": 50},
    ]
    raw = {"title": data["title"], "description": "", "segments": segs}
    (tmp_path / "raw" / f"{vid}.json").write_text(json.dumps(raw))


def test_leave_one_out_names_the_host_by_voice_and_the_guest_from_the_title(tmp_path):
    _export(tmp_path, "a", "Nikesh Arora", [0.0, 1.0, 0.0])
    _export(tmp_path, "b", "Badshah", [0.0, 0.0, 1.0])
    asked = []

    def model(system, user):
        asked.append(user)
        guest = "Nikesh Arora" if "Nikesh Arora" in user else "Badshah"
        return {"SPEAKER_01": {"name": guest, "confidence": 0.9}}

    ev = evaluate_naming(sorted((tmp_path / "turns").glob("*.turns.json")), tmp_path / "raw", model)

    total = ev.total()
    assert (total.right_seconds, total.wrong_seconds, total.unnamed_seconds) == (120.0, 0.0, 0.0)
    assert all("\nSPEAKER_00 (" not in u for u in asked)  # named by voice: not asked about
    assert ev.episodes[0].proposals["SPEAKER_00"].method == "voice"
    assert "| **all** | 100% | 0% | 0% | 0 |" in render_markdown(ev)
