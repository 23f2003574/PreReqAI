"""Consent is bound to one learner and one purpose, can be withdrawn, expires, and is erased with the learner."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend import learner_consent as lc
from backend.main import app
from backend.tests.test_prereqai_attempt_log_export import A, B, export, seed, server  # noqa: F401  (the same two-learner server fixture)

pytestmark = pytest.mark.prereqai
STATEMENT = "I agree that my answers may be used for research"


def put(client, headers, profile="me", **body):
    return client.put(f"/api/profiles/{profile}/consent", json={"statement": STATEMENT, **body}, headers=headers)


def real(client, headers, profile="me"):
    return export(client, headers, profile, provenance="real", provenance_evidence="classroom pilot")


def test_real_export_needs_a_recorded_consent_and_ignores_typed_text(server):
    seed(server, A)
    assert real(server, A).status_code == 403
    typed = export(server, A, provenance="real", provenance_evidence="pilot", consent_statement="learners agreed", consent_recorded_on="2026-12-01")
    assert typed.status_code in (403, 422)  # free text in the request is not a consent
    assert put(server, A).status_code == 200
    body = real(server, A).json()
    assert body["provenance"] == "real" and body["consent"]["statement"] == STATEMENT


def test_consent_of_one_learner_does_not_cover_another(server):
    seed(server, A)
    seed(server, B)
    put(server, A)
    assert real(server, A).status_code == 200 and real(server, B).status_code == 403
    assert server.get("/api/profiles/me/consent", headers=B).json()["state"] == "none"


def test_revocation_excludes_the_learner_and_keeps_an_audit_trail(server):
    seed(server, A)
    put(server, A)
    assert server.delete("/api/profiles/me/consent", headers=A).json()["state"] == "revoked"
    assert real(server, A).status_code == 403
    assert server.delete("/api/profiles/other/consent", headers=A).status_code == 404
    put(server, A)  # a new grant renews it
    assert real(server, A).status_code == 200


def test_expiry_and_a_record_given_for_another_learner_are_invalid(tmp_path):
    now = datetime(2026, 12, 9, tzinfo=timezone.utc)
    lc.grant(tmp_path, "ann", STATEMENT, expires_days=2, now=now)
    assert lc.status(tmp_path, "ann", now + timedelta(days=1))["valid"]
    assert lc.status(tmp_path, "ann", now + timedelta(days=2))["state"] == "expired"
    (tmp_path / "consents" / "bob.json").write_text((tmp_path / "consents" / "ann.json").read_text(), encoding="utf-8")  # copied: names ann, not bob
    assert lc.status(tmp_path, "bob")["state"] == "invalid"
    for bad in ({"statement": "short"}, {"statement": STATEMENT, "expires_days": 0}, {"statement": STATEMENT, "expires_days": True}):
        with pytest.raises(lc.ConsentError):
            lc.grant(tmp_path, "cy", **bad)


def test_deleting_a_profile_and_erasing_account_data_remove_consent(server, tmp_path):
    seed(server, A)
    put(server, A)
    assert any((tmp_path / "p").rglob("consents/*.json"))
    assert server.delete("/api/profiles/me?confirm=true", headers=A).status_code == 200
    assert not list((tmp_path / "p").rglob("consents/*.json"))
    seed(server, A)
    put(server, A)
    assert server.delete("/api/me/data?confirm=true", headers=A).status_code == 200
    assert not list((tmp_path / "p").rglob("consents/*.json"))
