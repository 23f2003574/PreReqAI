"""A claimed span with a unit, in scientific notation or written with a dash is an interval (audit 28 Dec 2026): "Training takes between 2 and 4 hours." against "Training takes 3 hours."
and "between 1e-5 and 1e-4" against 5e-5 were contradicted, and "32-128" was read as 32. Durations are compared in seconds; page, section and year ranges are no spans."""
import pytest

from backend.tutor.claim_support import _stated_spans, assess

pytestmark = pytest.mark.prereqai


@pytest.mark.parametrize("claim, passage, expected", [
    ("Training takes between 2 and 4 hours.", "Training takes 3 hours.", "supported"),
    ("Training takes between 2 and 4 hours.", "Training takes 150 minutes.", "supported"),
    ("Training takes between 2 and 4 hours.", "Training takes 5 hours.", "contradicted"),
    ("The learning rate is between 1e-5 and 1e-4.", "The learning rate is 5e-5.", "supported"),
    ("The learning rate is between 1e-5 and 1e-4.", "The learning rate is 3e-4.", "contradicted"),
    ("The batch size is 32-128.", "We use a batch size of 64.", "supported"),
    ("The batch size is 256-512.", "We use a batch size of 64.", "contradicted"),
])
def test_a_span_is_compared_as_an_interval(claim, passage, expected):
    assert assess(claim, [passage])[0]["verdict"] == expected


@pytest.mark.parametrize("text", ["The results are on pages 3-5.", "The model was trained in 2019-2021.", "See Section 3-4 for details."])
def test_pages_years_and_sections_are_no_spans(text):
    assert not any(is_span for _, _, _, is_span in _stated_spans(text))


@pytest.mark.parametrize("claim, passage, expected", [("Training takes 3 days.", "Training takes 72 hours.", "supported"), ("Training takes 3 days.", "Training takes 3 weeks.", "contradicted"),
                                                      ("The learning rate is 1e-4.", "The learning rate is 3e-4.", "contradicted")])
def test_point_values_are_unchanged(claim, passage, expected):
    assert assess(claim, [passage])[0]["verdict"] == expected
