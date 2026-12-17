"""Exporting real attempts: a CLI and an authenticated endpoint produce a predictive-log file with salted pseudonyms, the real answer format and honest provenance."""
import json
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.prereqai_eval import predictive
from backend.tutor import quiz_session

pytestmark = pytest.mark.prereqai
ALICE, BOB = "alice-token-123456", "bob-token-1234567"
A, B = {"Authorization": f"Bearer {ALICE}"}, {"Authorization": f"Bearer {BOB}"}


@pytest.fixture
def server(tmp_path, monkeypatch):
    for name in ("PREREQAI_API_TOKEN", "PREREQAI_API_TOKEN_NEXT", "PREREQAI_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PREREQAI_API_TOKENS", f"alice:{ALICE},bob:{BOB}")
    for name, folder in (("PREREQAI_SESSION_DIR", "s"), ("PREREQAI_PROFILE_DIR", "p"), ("PREREQAI_AUTH_DIR", "a")):
        monkeypatch.setenv(name, str(tmp_path / folder))
    (tmp_path / "p").mkdir(mode=0o700)
    return TestClient(app, base_url="http://127.0.0.1:8000")


def answer(client, headers, question_id, profile="me", right=True, confidence="medium"):
    concept, number, item = quiz_session._lookup(question_id)
    from backend import api_auth, learner_profile, principal

    with principal.use(api_auth.principal_of(headers["Authorization"])):  # puts the question into the profile, as an earlier answer would (a review grade never creates one)
        learner_profile.record_review(learner_profile.profile_path(learner_profile.configured_directory(), profile), question_id, concept, "good")
    served = client.get("/api/review/question", params={"question_id": question_id, "profile": profile}, headers=headers).json()  # each serving takes one answer
    options = served["options"]
    index = options.index(item["answer"]) if right else next(i for i, o in enumerate(options) if o != item["answer"])
    return client.post("/api/review/answer", json={"question_id": question_id, "choice": index, "confidence": confidence, "profile": profile, "serving": served["serving"]}, headers=headers)


def seed(client, headers, profile="me"):
    for question_id in ("Softmax:1", "Softmax:2", "Attention:1"):
        assert answer(client, headers, question_id, profile).status_code == 200


def export(client, headers, profile="me", **body):
    return client.post(f"/api/profiles/{profile}/attempt-log", json=body, headers=headers)


def test_the_profile_records_the_real_answer_format(server):
    seed(server, A)
    quiz = server.get("/api/profiles/me/export", headers=A).json()["quiz"]
    assert all(entry["answer_formats"] == {"choice": 1} for entry in quiz.values())


def test_exported_attempts_validate_and_evaluate_without_editing(server):
    seed(server, A)
    document = export(server, A).json()
    assert predictive.validate(document) and document["export"]["schema"] == "prereqai-attempt-log/1" and len(document["events"]) == 3
    assert {e["answer_format"] for e in document["events"]} == {"choice"} and document["provenance"] == "unknown"
    report = predictive.evaluate(predictive.merge([document]))
    assert report["learners"] >= 1 and report["provenance"] != "real" and report["validated_on_real_learners"] is False  # an export with no evidence is never reported as real learner validation


def test_two_exports_share_the_installation_pseudonym_and_a_supplied_salt_gives_another(server):
    seed(server, A)
    first, second = export(server, A).json(), export(server, A).json()
    assert {e["learner"] for e in first["events"]} == {e["learner"] for e in second["events"]}  # one learner, one pseudonym in every export
    same_a, same_b = export(server, A, salt="my-secret-salt").json(), export(server, A, salt="my-secret-salt").json()
    assert same_a["events"] == same_b["events"] and same_a["events"][0]["learner"] != first["events"][0]["learner"]
    assert "my-secret-salt" not in json.dumps(same_a) and same_a["export"]["pseudonymisation"]["salt_stored"] is False and same_a["export"]["pseudonymisation"]["anonymous"] is False


def test_the_pseudonym_is_not_an_unsalted_hash_of_the_name(server):
    import hashlib

    seed(server, A)
    learner = export(server, A).json()["events"][0]["learner"]
    assert learner not in {hashlib.sha256(f"|me".encode()).hexdigest()[:12], hashlib.sha256(b"me").hexdigest()[:16], hashlib.sha256(b"me").hexdigest()[:12]}
    with pytest.raises(predictive.LogError):
        predictive.pseudonym("me", "")


def test_another_learner_cannot_export_a_profile_and_an_unauthenticated_call_is_refused(server):
    seed(server, A)
    assert export(server, B).status_code == 404  # bob has no profile named "me": profiles are namespaced per principal
    assert export(server, {}).status_code in (401, 403)
    assert answer(server, B, "Softmax:1").status_code == 200 and export(server, B).json()["events"][0]["learner"] not in {e["learner"] for e in export(server, A).json()["events"]}


def test_without_authentication_the_endpoint_refuses(tmp_path, monkeypatch):
    for name in ("PREREQAI_API_TOKEN", "PREREQAI_API_TOKEN_NEXT", "PREREQAI_API_TOKENS", "PREREQAI_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path))
    assert TestClient(app, base_url="http://127.0.0.1:8000").post("/api/profiles/me/attempt-log", json={}).status_code == 403


def test_real_provenance_needs_evidence_and_an_empty_profile_exports_nothing(server):
    seed(server, A)
    assert export(server, A, provenance="real").status_code == 422
    assert export(server, A, provenance="real", provenance_evidence="classroom pilot, consent form 7").status_code == 403  # a label and free text are not a recorded consent
    assert server.put("/api/profiles/me/consent", json={"statement": "learner agreed to anonymous research use"}, headers=A).status_code == 200
    assert export(server, A, provenance="real", provenance_evidence="classroom pilot").json()["provenance"] == "real"
    assert export(server, A, "nobody").status_code == 404


def test_the_command_line_exports_a_profile_file_and_round_trips_into_the_evaluation(server, tmp_path):
    seed(server, A)
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps({**server.get("/api/profiles/me/export", headers=A).json(), "name": "learner-one"}), encoding="utf-8")
    out = tmp_path / "log.json"
    run = lambda *a: subprocess.run([sys.executable, "-m", "backend.prereqai_eval", *a], capture_output=True, text=True, env={**__import__("os").environ, "PREREQAI_EXPORT_KEY_DIR": str(tmp_path / "keys")}, cwd=str(__import__("pathlib").Path(__file__).resolve().parents[2]))
    done = run("--export-log", "--profile", str(profile), "--out", str(out))
    assert done.returncode == 0 and "NOT anonymous" in done.stderr
    log = json.loads(out.read_text(encoding="utf-8"))
    assert predictive.validate(log) and "learner-one" not in out.read_text(encoding="utf-8")
    assert run("--predictive", "--log", str(out), "--json").returncode == 0
    assert run("--export-log", "--profile", str(profile), "--provenance", "real").returncode == 2
    one, two = (json.loads(run("--export-log", "--profile", str(profile), "--salt", "s1").stdout) for _ in range(2))
    assert one["events"] == two["events"]


def test_a_profile_saved_before_formats_were_recorded_does_not_pretend_to_be_choice():
    document = predictive.export_documents([("x", {"quiz": {"Softmax:1": {"concept": "Softmax", "attempts": 1, "knew": 1, "missed": 0, "streak": 1, "last_outcome": "knew", "graded_attempts": 1, "graded_correct": 1}}})], salt="s")
    assert {e["answer_format"] for e in document["events"]} == {"unknown"} and predictive.validate(document)
