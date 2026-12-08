"""Mastery trajectory: the estimate after each dated assessed answer per concept, with its interval; sparse, empty and undated histories are said so, out-of-order events are sorted, learners cannot see each other's."""
import pytest
from fastapi.testclient import TestClient

from backend import learner_profile, mastery_model
from backend.main import app

pytestmark = pytest.mark.prereqai
ALICE, BOB = "alice-token-123456", "bob-token-1234567"
A, B = {"Authorization": f"Bearer {ALICE}"}, {"Authorization": f"Bearer {BOB}"}


def entry(concept, history, **extra):
    return {"concept": concept, "graded_attempts": len(history), "graded_correct": sum(c.startswith("1") for c in history), "graded_history": history, **extra}


def test_points_follow_dated_answers_in_time_order_and_use_the_mastery_estimate():
    quiz = {"Softmax:1": entry("Softmax", ["1m@2026-12-03T10:00:00Z", "0m@2026-12-01T10:00:00Z"]), "Softmax:2": entry("Softmax", ["1m@2026-12-02T10:00:00Z"])}
    row = learner_profile.mastery_trajectory(quiz)[0]
    assert [p["time"] for p in row["points"]] == ["2026-12-01T10:00:00Z", "2026-12-02T10:00:00Z", "2026-12-03T10:00:00Z"] and [p["answers"] for p in row["points"]] == [1, 2, 3]
    assert row["history"] == "ok" and row["quantity"] == "ability" and all(p["low"] <= p["p"] <= p["high"] for p in row["points"])
    last = row["points"][-1]
    full = mastery_model.estimate([(False, "medium", "Softmax:1"), (True, "medium", "Softmax:2"), (True, "medium", "Softmax:1")], None)
    assert last["p"] == pytest.approx(mastery_model.estimate([(False, "medium", "Softmax:1"), (True, "medium", "Softmax:2"), (True, "medium", "Softmax:1")], [__import__("datetime").datetime(2026, 12, d, 10, tzinfo=__import__("datetime").timezone.utc) for d in (1, 2, 3)])["p"]) and full is not None


def test_empty_one_answer_and_undated_histories_are_stated_not_invented():
    assert learner_profile.mastery_trajectory({}) == []
    one = learner_profile.mastery_trajectory({"A:1": entry("Attention", ["1m@2026-12-01T10:00:00Z"])})[0]
    assert one["history"] == "sparse" and len(one["points"]) == 1
    undated = learner_profile.mastery_trajectory({"A:1": entry("Attention", ["1m", "1m"], graded_first_at=None)})
    assert all(row["points"] == [] and row["history"] == "none" and row["undated_answers"] >= 0 for row in undated)


@pytest.fixture
def server(tmp_path, monkeypatch):
    for name in ("PREREQAI_API_TOKEN", "PREREQAI_API_TOKEN_NEXT", "PREREQAI_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PREREQAI_API_TOKENS", f"alice:{ALICE},bob:{BOB}")
    for name, folder in (("PREREQAI_SESSION_DIR", "s"), ("PREREQAI_PROFILE_DIR", "p"), ("PREREQAI_AUTH_DIR", "a")):
        monkeypatch.setenv(name, str(tmp_path / folder))
    (tmp_path / "p").mkdir(mode=0o700)
    return TestClient(app, base_url="http://127.0.0.1:8000")


def test_endpoint_is_learner_scoped_and_unknown_profiles_are_404(server):
    assert server.get("/api/profiles/me/trajectory", headers=A).status_code == 404
    assert server.get("/api/profiles/me/trajectory").status_code == 401
    server.patch("/api/profiles/me", json={"add_known": ["Softmax"]}, headers=A)
    body = server.get("/api/profiles/me/trajectory", headers=A).json()
    assert body["status"] == "success" and body["concepts"] == []
    assert server.get("/api/profiles/me/trajectory", headers=B).status_code == 404  # bob has no profile "me": alice's is not reachable
