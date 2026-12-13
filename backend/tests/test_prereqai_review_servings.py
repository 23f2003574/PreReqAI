"""One graded answer per review serving, and none right after the answer was shown.

Before this fix POST /api/review/answer graded whatever arrived: five immediate correct re-answers of a question whose answer the first reply had just shown were all recorded as assessed evidence
(graded_attempts 7, graded_correct 5 in the audit's probe). Now GET /api/review/question opens a serving that takes exactly one answer, and a reply within REVEAL_HOURS of the last shown answer is
checked but not recorded (neither mastery nor the schedule moves)."""
import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile, review_servings, spaced_review
from backend.main import app
from backend.session import session_manager
from backend.tutor.quiz_session import ASKABLE

pytestmark = pytest.mark.prereqai
client = TestClient(app, raise_server_exceptions=False)
CONCEPT = "Softmax"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path / "profiles"))
    session_manager.sessions.clear()
    for n in range(6):
        moment = spaced_review.now() - timedelta(days=8 - n)
        learner_profile.record_quiz(tmp_path / "profiles" / "me.json", f"{CONCEPT}:{n % 3 + 1}", CONCEPT, "knew", moment=moment, graded={"correct": True, "confidence": "medium"})
    yield tmp_path
    session_manager.sessions.clear()


def _entry(env, question_id=f"{CONCEPT}:1"):
    return learner_profile.load_full(env / "profiles" / "me.json")[0]["quiz"][question_id]


def _serve(question_id=f"{CONCEPT}:1"):
    return client.get("/api/review/question", params={"question_id": question_id, "profile": "me"})


def _right(served):
    item = ASKABLE[CONCEPT][int(served["question_id"].rpartition(":")[2]) - 1]
    return served["options"].index(item["answer"])


def _answer(served, choice=None, serving="from-serving", confidence="high"):
    body = {"question_id": served["question_id"], "choice": _right(served) if choice is None else choice, "confidence": confidence, "profile": "me"}
    if serving:
        body["serving"] = served["serving"] if serving == "from-serving" else serving
    return client.post("/api/review/answer", json=body)


def test_immediate_correct_reanswers_are_not_recorded_as_assessed_evidence(env):
    before = _entry(env)
    first = _answer(_serve().json()).json()
    assert first["evidence"] == "assessed" and first["recorded"] is True
    replies = []
    for _ in range(5):  # the audit's probe: five more right answers straight after the answer was shown
        served = _serve().json()
        assert served["graded"] is False
        replies.append(_answer(served).json())
    assert all(r["status"] == "success" and r["correct"] and r["evidence"] == "practice" and r["recorded"] is False for r in replies)
    after = _entry(env)
    assert after["graded_attempts"] == before["graded_attempts"] + 1 and after["graded_correct"] == before["graded_correct"] + 1  # was + 6 and + 6
    assert after["due"] == first["next_review"]  # practice does not push the next review away


def test_a_serving_takes_one_answer(env):
    served = _serve().json()
    assert _answer(served).status_code == 200
    second = _answer(served)
    assert second.status_code == 409 and "serving" in second.json()["error"]["message"]


def test_an_answer_without_a_serving_or_with_another_servings_id_is_refused_and_changes_nothing(env):
    snapshot = (env / "profiles" / "me.json").read_bytes()
    assert client.post("/api/review/answer", json={"question_id": f"{CONCEPT}:2", "choice": 0, "confidence": "high", "profile": "me"}).status_code == 409
    served = _serve().json()
    assert _answer(served, serving="0123456789abcdef").status_code == 409
    assert (env / "profiles" / "me.json").read_bytes() == snapshot
    assert _answer(served).status_code == 200  # the right serving is still open after a mismatched id


def test_a_newer_serving_replaces_the_older_one(env):
    old, new = _serve().json(), _serve().json()
    assert old["serving"] != new["serving"]
    assert _answer(old).status_code == 409 and _answer(new).status_code == 200


def test_the_answer_is_graded_against_the_options_as_they_were_served(env, monkeypatch):
    served = _serve().json()
    from backend.tutor import diagnostic

    monkeypatch.setattr(diagnostic, "order_for_attempt", lambda question_id, n: list(reversed(served["options"])))  # the order the server would compute now differs
    assert _answer(served).json()["correct"] is True


def test_an_old_serving_expires(env, monkeypatch):
    served = _serve().json()
    later = spaced_review.now() + timedelta(hours=review_servings.SERVING_HOURS + 1)
    monkeypatch.setattr(spaced_review, "now", lambda: later)
    assert _answer(served).status_code == 409


def test_a_spaced_review_after_the_reveal_window_counts_again(env, monkeypatch):
    assert _answer(_serve().json()).json()["evidence"] == "assessed"
    later = spaced_review.now() + timedelta(hours=review_servings.REVEAL_HOURS + 1)
    monkeypatch.setattr(spaced_review, "now", lambda: later)
    served = _serve().json()
    assert served["graded"] is True and _answer(served).json()["evidence"] == "assessed"


def test_servings_are_owner_only_and_erased_with_the_profile(env):
    _serve()
    path = review_servings.path_for(env / "profiles", "me")
    assert path.exists() and path.stat().st_mode & 0o077 == 0
    stored = json.loads(path.read_text(encoding="utf-8"))["servings"]
    assert set(stored) == {f"{CONCEPT}:1"} and set(stored[f"{CONCEPT}:1"]) == {"id", "served_at", "options"}  # ids, times and the options as shown: never which one is right
    assert client.delete("/api/profiles/me", params={"confirm": "true"}).status_code == 200
    assert not path.exists()


def test_the_reveal_window_is_the_mastery_models_block_window():
    from backend import mastery_model

    assert review_servings.REVEAL_HOURS == mastery_model.SPACING_HOURS == 12.0
