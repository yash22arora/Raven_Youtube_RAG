from raven.retrieval.tools import without_names


def test_without_names_drops_the_filtered_name_and_its_possessive():
    assert without_names("Nikhil Kamath marriage views", ["Nikhil Kamath"]) == "marriage views"
    assert without_names("What are Nikhil's views on marriage?", ["Nikhil Kamath"]) == (
        "What are views on marriage"
    )
    assert without_names("kamath on taxes", ["Nikhil Kamath"]) == "on taxes"


def test_without_names_keeps_the_query_when_nothing_is_left():
    assert without_names("Nikhil Kamath", ["Nikhil Kamath"]) == "Nikhil Kamath"
