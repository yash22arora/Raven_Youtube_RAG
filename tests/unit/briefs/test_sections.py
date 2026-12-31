from raven.briefs.sections import Section, drop_ranges, make_sections, split_span

BOUNDS = [float(b) for b in range(0, 3600, 30)]  # a chunk boundary every 30 s


def test_s2_no_chapters_gives_windows_of_about_eight_minutes_at_chunk_boundaries():
    sections = make_sections(0.0, 3000.0, None, BOUNDS)
    assert sections[0].start == 0.0 and sections[-1].end == 3000.0
    assert all(s.title is None for s in sections)
    for a, b in zip(sections, sections[1:], strict=False):
        assert a.end == b.start and a.end in BOUNDS  # contiguous, cut at a boundary
    assert all(240 <= s.end - s.start <= 720 for s in sections)


def test_s1_chapters_are_sections_and_keep_their_titles():
    chapters = [
        {"start": 0.0, "title": "Intro"},
        {"start": 300.0, "title": "Gold"},
        {"start": 700.0, "title": "Gen Z"},
    ]
    assert make_sections(0.0, 1000.0, chapters, BOUNDS) == [
        Section(0.0, 300.0, "Intro"),
        Section(300.0, 700.0, "Gold"),
        Section(700.0, 1000.0, "Gen Z"),
    ]


def test_s1_a_long_chapter_is_split_and_a_short_one_joins_the_next():
    chapters = [
        {"start": 0.0, "title": "Cold open"},  # 40 s: joins "Main"
        {"start": 40.0, "title": "Main"},  # 2000 s: split
        {"start": 2040.0, "title": "Outro"},  # 30 s, last: joins the previous
    ]
    sections = make_sections(0.0, 2070.0, chapters, BOUNDS)
    assert sections[0].start == 0.0 and sections[-1].end == 2070.0
    assert {s.title for s in sections} == {"Main"}
    assert len(sections) >= 3 and all(s.end - s.start <= 900 for s in sections)


def test_s3_a_long_episode_never_has_more_than_the_cap():
    sections = make_sections(0.0, 4 * 3600.0, None, [float(b) for b in range(0, 14400, 30)])
    assert len(sections) <= 24 and sections[-1].end == 4 * 3600.0
    many = [{"start": float(i * 70), "title": f"c{i}"} for i in range(60)]
    assert len(make_sections(0.0, 4200.0, many, BOUNDS)) <= 24


def test_split_span_cuts_at_the_goal_when_no_boundary_is_near():
    assert split_span(0.0, 1000.0, [], 480.0) == [(0.0, 480.0), (480.0, 1000.0)]


def test_s4_drop_ranges_removes_overlapping_items():
    items = [Section(0, 10), Section(10, 20), Section(30, 40)]
    assert drop_ranges(items, [(5.0, 12.0)]) == [Section(30, 40)]
    assert drop_ranges(items, []) == items
