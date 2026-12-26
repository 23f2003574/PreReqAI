"""Which is best (reported 26 Dec 2026): on an error column ("FID scores (lower is better)") the tutor named the largest figure the best model, and "Which method is best on WHAS?"
was not answered when the benchmarks are the rows and the methods the columns (DeepSurv's concordance table). Literal "highest" and "lowest" keep their meaning."""
import pytest
from fastapi.testclient import TestClient

pytest.importorskip("reportlab")

from reportlab.pdfgen import canvas as rl  # noqa: E402

from backend.main import app  # noqa: E402

pytestmark = pytest.mark.prereqai
PROSE = "We study image generation and report all of the results in the tables below, comparing three models on several datasets."


def _table(c, y, rows, widths, caption):
    c.drawString(60, y + 10, caption)
    for r, row in enumerate(rows):
        for i, cell in enumerate(row):
            c.drawString(60 + sum(widths[:i]) + 4, y - r * 14 - 10, cell)
    for r in range(len(rows) + 1):
        c.line(60, y - r * 14, 60 + sum(widths), y - r * 14)
    edge = 0
    for width in [0, *widths]:
        edge += width
        c.line(60 + edge, y, 60 + edge, y - len(rows) * 14)


def _pdf(path, rows, widths, caption):
    c = rl.Canvas(str(path), pagesize=(612, 792), invariant=1)
    c.setFont("Helvetica", 9)
    for k in range(6):
        c.drawString(60, 740 - k * 12, PROSE)
    _table(c, 640, rows, widths, caption)
    for k in range(6):
        c.drawString(60, 520 - k * 12, PROSE)
    c.save()


@pytest.fixture
def ask(tmp_path, monkeypatch):
    monkeypatch.setenv("PREREQAI_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.delenv("PREREQAI_PROFILE_DIR", raising=False)
    client = TestClient(app, base_url="http://localhost")

    def start(rows, widths, caption):
        _pdf(tmp_path / "t.pdf", rows, widths, caption)
        with open(tmp_path / "t.pdf", "rb") as handle:
            session = client.post("/api/prerequisites/analyze", files={"paper": ("t.pdf", handle, "application/pdf")}).json()["session_id"]
        return lambda question: client.post(f"/api/session/{session}/question", json={"question": question}).json()["responses"][0]["answer"]
    return start


FID = [["Model", "CIFAR-10", "CelebA"], ["Alpha", "3.17", "5.20"], ["Beta", "9.41", "11.30"], ["Gamma", "6.02", "7.75"]]


def test_best_on_a_lower_is_better_table_is_the_smallest_figure(ask):
    answer = ask(FID, [90, 90, 90], "Table 1: FID scores on two datasets (lower is better).")
    assert answer("Which model is best on CIFAR-10?").startswith("Alpha is lowest (best, as lower is better here) on CIFAR-10") and "at 3.17" in answer("Which model is best on CIFAR-10?")
    assert answer("Which model is worst on CIFAR-10?").startswith("Beta is highest (worst, as lower is better here)")
    assert answer("Which model is highest on CIFAR-10?").startswith("Beta is highest on CIFAR-10") and "as lower is better" not in answer("Which model is highest on CIFAR-10?")


def test_best_on_a_higher_is_better_table_is_unchanged(ask):
    answer = ask(FID, [90, 90, 90], "Table 1: Accuracy scores on two datasets.")
    assert answer("Which model is best on CIFAR-10?").startswith("Beta is highest on CIFAR-10") and "lower is better" not in answer("Which model is best on CIFAR-10?")


def test_a_table_with_the_benchmarks_as_rows_is_ranked_across_its_columns(ask):
    answer = ask([["Dataset", "CoxPH", "RSF", "DeepSurv"], ["WHAS", "0.816", "0.894", "0.861"], ["SUPPORT", "0.583", "0.601", "0.612"], ["METABRIC", "0.620", "0.634", "0.643"]],
                 [90, 70, 70, 70], "Table 2: Concordance index of each method on three datasets.")
    assert answer("Which method is best on WHAS?").startswith("RSF is highest on WHAS in Table 2") and "at 0.894" in answer("Which method is best on WHAS?")
    assert answer("Which method is best on METABRIC?").startswith("DeepSurv is highest on METABRIC")
