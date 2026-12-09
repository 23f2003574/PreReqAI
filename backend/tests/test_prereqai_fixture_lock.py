import json

import pytest

from backend.prereqai_eval import fixture_lock, gate

pytestmark = pytest.mark.prereqai
WHY = "replaced because the case wording leaked the answer"


@pytest.fixture
def area(tmp_path):
    (tmp_path / "x_heldout.json").write_text('{"a": 1}', encoding="utf-8")
    return tmp_path, tmp_path / "locks.json"


def _register(area, name="x_heldout.json", why=WHY):
    return fixture_lock.register(name, why, fixtures=area[0], locks=area[1])


def test_unchanged_fixture_passes(area):
    _register(area)
    assert fixture_lock.check(area[0], area[1]) == []


def test_modified_fixture_fails(area):
    _register(area)
    (area[0] / "x_heldout.json").write_text('{"a": 2}', encoding="utf-8")
    assert any("content changed" in p for p in fixture_lock.check(area[0], area[1]))


def test_added_protected_fixture_requires_registration(area):
    _register(area)
    (area[0] / "y_blinded.json").write_text("{}", encoding="utf-8")
    assert any("y_blinded.json: protected fixture is not registered" in p for p in fixture_lock.check(area[0], area[1]))


def test_authorised_update_is_recorded_and_chained(area):
    first = _register(area)
    (area[0] / "x_heldout.json").write_text('{"a": 2}', encoding="utf-8")
    second = _register(area, why="the first version was found to share wording with a rule")
    assert second["previous_sha256"] == first["sha256"]
    assert fixture_lock.check(area[0], area[1]) == []
    assert len(json.loads(area[1].read_text())["fixtures"]["x_heldout.json"]) == 2


def test_register_refuses_empty_justification_and_unchanged_content(area):
    with pytest.raises(ValueError):
        _register(area, why="short")
    _register(area)
    with pytest.raises(ValueError):
        _register(area, why="registering again with no change at all")


def test_tampered_history_is_detected(area):
    _register(area)
    (area[0] / "x_heldout.json").write_text('{"a": 2}', encoding="utf-8")
    _register(area, why="a legitimate replacement with a stated reason")
    data = json.loads(area[1].read_text())
    data["fixtures"]["x_heldout.json"][1]["previous_sha256"] = "0" * 64
    area[1].write_text(json.dumps(data), encoding="utf-8")
    assert any("does not chain" in p for p in fixture_lock.check(area[0], area[1]))


def test_gate_check_cannot_be_switched_off_by_thresholds(monkeypatch):
    monkeypatch.setattr(fixture_lock, "check", lambda *a, **k: ["x: content changed"])
    checks = []
    gate.fixture_lock_checks(checks)  # takes no floors argument: nothing configurable can relax it
    assert checks[0]["passed"] is False and checks[0]["group"] == "fixture_locks"


def test_real_fixtures_are_locked():
    assert fixture_lock.check() == []
    assert {"claim_grounding_heldout.json", "retrieval_questions_blinded.json", "retrieval_questions_cot_holdout.json"} <= set(fixture_lock.protected_files())
