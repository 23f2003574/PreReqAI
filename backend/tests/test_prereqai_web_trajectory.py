"""The page calls the trajectory endpoint and reads only fields the API returns; the endpoint is learner-scoped and handles empty and unknown profiles."""
from pathlib import Path

import pytest

from backend.tests.test_prereqai_attempt_log_export import A, B, answer, server  # noqa: F401  (the two-learner authenticated server)

pytestmark = pytest.mark.prereqai
PAGE = (Path(__file__).resolve().parents[1] / "web" / "index.html").read_text(encoding="utf-8")


def test_the_page_calls_the_trajectory_endpoint_and_reads_the_documented_fields():
    for fragment in ('"/trajectory"', "row.undated_answers", "row.history", "q.low", "q.high", "q.correct", "q.mastered", "trajectoryBtn", "too few to read a trend", "no progress to show"):
        assert fragment in PAGE, fragment
    assert "innerHTML" not in PAGE.split("// ---- mastery over time")[1]  # built with DOM calls only


def test_every_field_the_page_reads_exists_in_the_response(server):
    for number in (1, 2, 3):
        assert answer(server, A, f"Softmax:{number}").status_code == 200
    row = server.get("/api/profiles/me/trajectory", headers=A).json()["concepts"][0]
    assert {"concept", "answers", "undated_answers", "history", "points"} <= set(row)
    assert {"time", "p", "low", "high", "correct", "mastered"} <= set(row["points"][0]) and row["history"] == "ok"
    assert all(point["low"] <= point["p"] <= point["high"] for point in row["points"])


def test_another_learner_cannot_see_the_trajectory_and_unknown_profiles_are_404(server):
    answer(server, A, "Softmax:1")
    assert server.get("/api/profiles/me/trajectory", headers=B).status_code == 404  # bob has no profile "me": alice's is not reachable
    assert server.get("/api/profiles/nobody/trajectory", headers=A).status_code == 404
    assert server.get("/api/profiles/me/trajectory").status_code in (401, 403)
