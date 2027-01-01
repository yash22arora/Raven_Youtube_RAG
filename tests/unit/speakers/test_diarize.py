def test_progress_hook_turns_pyannote_steps_into_one_fraction():
    from raven.speakers.diarize import progress_hook

    seen = []
    hook = progress_hook(seen.append)
    hook("segmentation", None, file={}, total=10, completed=5)
    hook("segmentation", None, file={})  # a step reported once, without counts: done
    hook("embeddings", None, total=200, completed=100)
    hook("speaker_counting", None)  # steps it doesn't know are ignored
    hook("embeddings", None, total=0, completed=0)  # no division by zero
    assert seen == [0.125, 0.25, 0.6, 0.95]


def test_a_diarizer_whose_pyannote_has_no_hook_still_runs():
    from raven.speakers.diarize import PyannoteDiarizer

    calls = []

    def old_pipeline(audio, **kwargs):
        calls.append(kwargs)
        if "hook" in kwargs:
            raise TypeError("__call__() got an unexpected keyword argument 'hook'")
        return "output"

    d = PyannoteDiarizer(progress=lambda f: None)
    assert d._run(old_pipeline, {}) == "output"
    assert calls == [{"hook": calls[0]["hook"]}, {}]
    assert PyannoteDiarizer()._run(old_pipeline, {}) == "output"  # no progress: no hook passed
