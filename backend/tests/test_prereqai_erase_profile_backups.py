"""Deleting a profile, or erasing a learner's data, also deletes the versioned backups (NAME.json.v1.bak, ...) that hold an older copy of the same data: exactly that profile's, however many there are."""
import json

import pytest
from fastapi.testclient import TestClient

from backend import learner_profile
from backend.main import app

pytestmark = pytest.mark.prereqai


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_PROFILE_DIR", str(tmp_path))
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    return tmp_path


@pytest.fixture
def client(folder):
    return TestClient(app, base_url="http://localhost")


def old_profile(folder, client, name, version=1):
    (folder / f"{name}.json").write_text(json.dumps({"format": learner_profile.FORMAT, "schema_version": version, "known": ["Linear Algebra"], "studied": ["Calculus"]}))
    assert client.patch(f"/api/profiles/{name}", json={"add_known": ["Probability"]}).status_code == 200


def files(folder):
    return sorted(p.name for p in folder.iterdir() if p.name.endswith((".json", ".bak")))


def test_deleting_a_profile_removes_every_one_of_its_backups(folder, client):
    old_profile(folder, client, "ann")
    (folder / "ann.json.v2.bak").write_text("{}")
    assert files(folder) == ["ann.json", "ann.json.v1.bak", "ann.json.v2.bak"]
    assert client.delete("/api/profiles/ann", params={"confirm": True}).json()["deleted"] is True
    assert files(folder) == []


def test_profiles_with_a_similar_name_keep_their_files(folder, client):
    for name in ("ann", "ann2", "ann-v1", "joann"):
        old_profile(folder, client, name)
    client.delete("/api/profiles/ann", params={"confirm": True})
    assert files(folder) == sorted(f"{n}{end}" for n in ("ann2", "ann-v1", "joann") for end in (".json", ".json.v1.bak"))


def test_a_profile_without_a_backup_is_deleted_and_a_second_deletion_is_404(folder, client):
    client.patch("/api/profiles/bob", json={"add_known": ["Probability"]})
    assert client.delete("/api/profiles/bob", params={"confirm": True}).status_code == 200
    assert client.delete("/api/profiles/bob", params={"confirm": True}).status_code == 404


def test_a_backup_left_by_an_earlier_deletion_can_still_be_deleted(folder, client):
    (folder / "ann.json.v1.bak").write_text("{}")
    assert client.delete("/api/profiles/ann").status_code == 422 and files(folder) == ["ann.json.v1.bak"]
    assert client.delete("/api/profiles/ann", params={"confirm": True}).status_code == 200 and files(folder) == []


def test_erasing_all_data_removes_and_counts_all_backups_and_is_repeatable(folder, client):
    old_profile(folder, client, "ann")
    old_profile(folder, client, "bob")
    (folder / "gone.json.v2.bak").write_text("{}")
    (folder / "notes.txt.bak").write_text("mine")
    removed = client.delete("/api/me/data", params={"confirm": True}).json()["removed"]
    assert removed["profiles"] == 2 and removed["profile_backups"] == 3
    assert files(folder) == ["notes.txt.bak"]  # not a profile backup: never touched
    again = client.delete("/api/me/data", params={"confirm": True}).json()["removed"]
    assert again["profiles"] == 0 and again["profile_backups"] == 0


def test_a_backup_that_cannot_be_deleted_is_not_reported_as_deleted(folder, client, monkeypatch):
    old_profile(folder, client, "ann")
    real = type(folder).unlink

    def refuse(self, *args, **kwargs):
        if self.name.endswith(".bak"):
            raise PermissionError(13, "Permission denied")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(type(folder), "unlink", refuse)
    assert client.delete("/api/profiles/ann", params={"confirm": True}).status_code == 500
    assert files(folder) == ["ann.json", "ann.json.v1.bak"]
