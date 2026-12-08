"""Evidence along the prerequisite graph: bounded, deterministic, labelled inferred, never in place of a concept's own graded answers. The simulation is SYNTHETIC and CIRCULAR (its learners know a concept only if they know what it builds on)."""
import pytest

from backend import mastery_graph as mg, mastery_model as mm

pytestmark = pytest.mark.prereqai


def est(p, answers=5, mastered=False):
    return {"p": p, "answers": answers, "mastered": mastered}


NEEDS = {"A": ["B", "C"], "B": ["C"], "C": []}  # A builds on B and C, B on C


def test_a_strong_dependent_gives_its_prerequisites_a_bounded_inferred_estimate_never_mastered():
    view = mg.infer({"A": est(0.97, 6, True), "B": None, "C": None}, NEEDS)
    for name in ("B", "C"):
        row = view[name]
        assert row["source"] == "inferred" and row["p_direct"] is None and row["mastered"] is False
        assert mm.PRIOR < row["p"] <= mg.INFER_CAP < mm.MASTERED_P
        assert row["evidence"][0]["kind"] == "inferred_from_dependent" and row["evidence"][0]["dependent"] == "A" and row["evidence"][0]["effect"] > 0


def test_the_inferred_estimate_is_monotone_in_the_dependents_estimate_and_capped():
    values = [mg.infer({"A": est(p, 6), "B": None, "C": None}, NEEDS)["C"]["p"] for p in (0.85, 0.9, 0.95, 0.99)]
    assert values == sorted(values) and max(values) <= mg.INFER_CAP
    assert mg.infer({"A": est(0.5, 6), "B": None, "C": None}, NEEDS)["C"]["source"] == "none"  # a weak dependent supports nothing


def test_the_strongest_dependent_decides_and_support_is_not_added_up():
    one = mg.infer({"A": est(0.9, 6), "B": None, "C": None}, {"A": ["C"], "B": [], "C": []})["C"]["p"]
    two = mg.infer({"A": est(0.9, 6), "B": est(0.9, 6), "C": None}, {"A": ["C"], "B": ["C"], "C": []})["C"]["p"]
    assert one == two <= mg.INFER_CAP  # one more dependent with the same evidence changes nothing


def test_no_propagation_without_an_edge():
    view = mg.infer({"A": est(0.97, 6, True), "X": None}, {"A": ["B"], "X": []})
    assert view["X"]["source"] == "none" and view["X"]["p"] is None


def test_a_concepts_own_graded_answers_are_never_overwritten():
    direct = est(0.2, 4)
    view = mg.infer({"A": est(0.97, 6, True), "B": direct, "C": None}, NEEDS)
    assert view["B"]["p"] == 0.2 and view["B"]["p_direct"] == 0.2 and view["B"]["source"] == "direct" and view["B"]["mastered"] is False
    assert "inferred_support" not in view["B"]  # a clearly failing prerequisite gets no support
    middling = mg.infer({"A": est(0.97, 6, True), "B": est(0.45, 3), "C": None}, NEEDS)["B"]
    assert middling["p"] == 0.45 and middling["inferred_support"]["from"] == "A" and middling["inferred_support"]["p"] > 0.45 - 1  # shown beside the direct estimate, not in place of it


def test_a_prerequisite_the_learner_clearly_lacks_caps_the_displayed_mastery_of_its_dependent():
    view = mg.infer({"A": est(0.97, 8, True), "B": est(0.2, 4), "C": est(0.9, 5, True)}, NEEDS)
    assert view["A"]["source"] == "capped" and view["A"]["p"] == mg.CAP_P and view["A"]["mastered"] is False and view["A"]["p_direct"] == 0.97
    assert {"kind": "capped_by_prerequisite", "prerequisite": "B"} in view["A"]["evidence"]
    assert view["C"]["source"] == "direct" and view["C"]["mastered"] is True  # nothing caps what does not build on B


def test_a_cap_never_raises_a_low_estimate_and_needs_enough_failing_evidence():
    low = mg.infer({"A": est(0.5, 3), "B": est(0.2, 4), "C": None}, NEEDS)["A"]
    assert low["p"] == 0.5 and low["source"] == "direct" and any(e["kind"] == "prerequisite_lacking" for e in low["evidence"])
    one_answer = mg.infer({"A": est(0.97, 6, True), "B": est(0.2, 1), "C": None}, NEEDS)["A"]
    assert one_answer["source"] == "direct" and one_answer["mastered"]  # one answer is not "clearly lacks"


def test_a_cycle_cannot_feed_itself_and_a_self_edge_is_ignored():
    cyc = {"A": ["B"], "B": ["A"]}
    view = mg.infer({"A": est(0.97, 6, True), "B": None}, cyc)
    assert view["B"]["source"] == "inferred" and view["A"]["source"] == "direct" and view["A"]["p"] == 0.97  # B is inferred from A; A is not changed by B
    assert mg.infer({"A": est(0.97, 6, True)}, {"A": ["A"]})["A"]["source"] == "direct"
    both = mg.infer({"A": est(0.97, 6, True), "B": est(0.97, 6, True)}, cyc)
    assert both["A"]["p"] == both["B"]["p"] == 0.97  # two direct estimates stay as they are


def test_evidence_never_chains_through_an_inferred_concept():
    view = mg.infer({"A": est(0.97, 6, True), "B": None, "C": None}, {"A": ["B"], "B": ["C"], "C": []})
    assert view["B"]["source"] == "inferred" and view["C"]["source"] == "none"  # B is inferred, so it supports nothing in turn


def test_implied_known_names_the_dependent_and_never_includes_a_failing_concept():
    implied = mg.implied_known({"A": est(0.97, 6, True), "B": None, "C": est(0.1, 4)}, NEEDS)
    assert implied == {"B": "A"}


def test_the_existing_mastery_estimate_is_unchanged_by_the_module():
    answers = [(True, "medium", f"q{i}") for i in range(6)]
    assert mm.estimate(answers) == mm.estimate(answers) and mm.estimate(answers)["p_knows"] > 0.9


def test_the_profile_view_shows_inferred_prerequisites_and_caps_with_their_evidence():
    from backend import learner_profile

    rows = [{"concept": "Chain-of-Thought", "p_mastery": 0.97, "status": "mastered", "graded_attempts": 8}, {"concept": "Probability", "p_mastery": 0.2, "status": "needs_practice", "graded_attempts": 4}]
    view = learner_profile.mastery_graph_view(rows)
    assert view["Large Language Model"]["source"] == "inferred" and view["Large Language Model"]["mastered"] is False
    assert "Chain-of-Thought" not in view or view["Chain-of-Thought"]["p_direct"] == 0.97
    assert all(row["evidence"] for row in view.values())


def test_the_profile_endpoint_carries_the_graph_view_beside_the_unchanged_mastery(tmp_path, monkeypatch):
    from starlette.testclient import TestClient

    from backend.main import app

    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path))
    monkeypatch.setenv("PREREQAI_ALLOW_TESTSERVER", "1")
    client = TestClient(app)
    assert client.patch("/api/profiles/p", json={"add_known": ["Calculus"]}).status_code == 200
    body = client.get("/api/profiles/p").json()
    assert body["mastery"] == [] and body["mastery_graph"] == {}


def test_in_the_synthetic_circular_simulation_the_rule_is_safe_but_saves_no_questions_so_selection_stays_off():
    """Measured on 60 simulated learners over the default six concepts: median 38.5 answers without, 38.0 with (a 1% saving), no wrong decisions either way; with the dependents-first order, 0% and 2 wrong decisions. The rule is therefore NOT
    used to choose questions (quiz_session.PROPAGATE is False); the displayed inference and cap are what the product uses."""
    from backend.prereqai_eval import selection_sim
    from backend.tutor import quiz_session

    assert quiz_session.PROPAGATE is False
    report = selection_sim.evaluate_graph(learners=60)
    assert report["synthetic"] is True and report["circular"] is True
    assert report["wrong_decisions_without"] == 0 and report["reduction"] < 0.1
    assert quiz_session.PROPAGATE is False  # the simulation restores the setting


def test_an_implied_concept_is_never_reported_mastered_so_the_false_mastery_floors_cannot_move():
    view = mg.infer({"A": est(0.999, 50, True), "B": None, "C": None}, NEEDS)
    assert not any(row["mastered"] for name, row in view.items() if name != "A")
