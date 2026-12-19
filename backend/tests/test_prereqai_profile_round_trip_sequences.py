"""Every learner state PreReqAI itself writes re-imports unchanged (19 Dec audit task 2): systematic and seeded-random sequences of review grades and session-quiz answers, given early, on time
and late, are exported and imported back; the held state an early success leaves after a miss (last outcome knew, streak 0) is accepted only when the entry records that early answer."""
import itertools
import json
import random
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile, spaced_review
from backend.main import app

pytestmark = pytest.mark.prereqai
HEADERS = {"Content-Type": "application/json"}
START = spaced_review.parse_time("2026-12-01T09:00:00Z")
STEPS = ("again", "hard", "good", "easy", "knew", "missed")
GAPS_HOURS = (0.03, 2, 5, 13, 30, 80, 400)


def apply(entry, step, moment, graded_answer):
    graded = {"correct": step not in ("again", "missed"), "confidence": "high", "answer_format": "choice", "seconds": 9} if graded_answer else None
    if step in spaced_review.GRADES:
        return spaced_review.graded_update(entry, "Softmax", step, moment, "Medium", graded)
    return spaced_review.update(entry, "Softmax", step, moment, graded)


def assert_reimports(entry, moment):
    stored = learner_profile._quiz_entries({"Softmax:1": entry})  # what an import parses
    learner_profile.validate_imported(stored, moment)  # raises ProfileError on a state the importer refuses
    assert stored["Softmax:1"] == entry, "the parsed entry must carry exactly what was written"


def run(sequence, gaps, graded_answers):
    entry, moment = None, START
    for step, gap, graded_answer in zip(sequence, gaps, graded_answers):
        moment += timedelta(hours=gap)
        entry = apply(entry, step, moment, graded_answer)
        assert_reimports(entry, moment)
    return entry


@pytest.mark.parametrize("sequence", list(itertools.product(STEPS, repeat=3)))
def test_every_three_step_sequence_at_every_spacing_reimports(sequence):
    for gaps in itertools.product((0.03, 13, 400), repeat=3):
        run(sequence, gaps, (True, False, True))


def test_long_seeded_random_histories_reimport():
    rng = random.Random(20261219)
    for _ in range(300):
        length = rng.randint(1, 25)
        run([rng.choice(STEPS) for _ in range(length)], [rng.choice(GAPS_HOURS) for _ in range(length)], [rng.random() < 0.6 for _ in range(length)])


def test_an_early_success_after_a_miss_is_recorded_and_held():
    entry = apply(None, "again", START, True)
    entry = apply(entry, "good", START + timedelta(minutes=2), True)
    assert (entry["last_outcome"], entry["streak"], entry["early_answers"], entry["knew"], entry["missed"]) == ("knew", 0, 1, 1, 1)
    assert entry["due"] == spaced_review.stamp(START + spaced_review.MISSED_RETRY)  # the wait was not lengthened


@pytest.mark.parametrize("changes", [
    {"knew": 2, "missed": 1, "attempts": 3, "streak": 0, "last_outcome": "knew"},  # the Dec 18 case: no early answer recorded
    {"knew": 2, "missed": 0, "attempts": 2, "streak": 0, "last_outcome": "knew", "early_answers": 1},  # held at 0 without any miss is impossible
    {"knew": 2, "missed": 1, "attempts": 3, "streak": 2, "last_outcome": "missed", "early_answers": 1},
])
def test_states_no_answer_sequence_produces_are_still_refused(changes):
    entry = {"concept": "Softmax", "first_seen": "2026-12-01T00:00:00Z", "last_seen": "2026-12-02T00:00:00Z", "interval_hours": 4, "due": "2026-12-02T04:00:00Z", **changes}
    with pytest.raises(learner_profile.ProfileError, match="streak"):
        learner_profile.validate_imported(learner_profile._quiz_entries({"Softmax:1": entry}))


@pytest.mark.parametrize("early", [0, True, "1", 5])
def test_a_malformed_early_answer_count_is_refused(early):
    entry = {"concept": "Softmax", "attempts": 3, "knew": 2, "missed": 1, "streak": 0, "last_outcome": "knew", "first_seen": "2026-12-01T00:00:00Z", "last_seen": "2026-12-02T00:00:00Z",
             "interval_hours": 4, "due": "2026-12-02T04:00:00Z", "early_answers": early}
    with pytest.raises(learner_profile.ProfileError):
        learner_profile._quiz_entries({"Softmax:1": entry})


def test_the_reproduced_review_export_reimports_through_the_api(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path))
    client = TestClient(app, base_url="http://localhost")
    path = learner_profile.profile_path(str(tmp_path), "a")
    learner_profile.save(path, [], [], {})
    learner_profile.record_quiz(path, "Softmax:1", "Softmax", "knew")
    for grade in ("again", "good"):
        assert client.post("/api/review/grade", json={"profile": "a", "question_id": "Softmax:1", "concept": "Softmax", "grade": grade}).status_code == 200
    exported = client.get("/api/profiles/a/export")
    response = client.post("/api/profiles/b/import", content=exported.content, headers=HEADERS)
    assert response.status_code == 200, response.text
    original = json.loads(exported.content)["quiz"]["Softmax:1"]
    copied = learner_profile.load_full(learner_profile.profile_path(str(tmp_path), "b"))[0]["quiz"]["Softmax:1"]
    assert {k: v for k, v in copied.items() if k != "imported_at"} == {k: v for k, v in original.items() if k != "imported_at"}
