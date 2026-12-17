"""The shipped tutor finds paper facts through the HTTP route (17 Dec audit task 2): the passage search gets the learner's own words (the rule matchers still get the
canonical names), front matter (title, byline, e-mail) is never quoted as evidence, and a parameter's value sentence ("β = 0.1", "batch size of 64") ranks for a value question."""
import re

import pytest
from fastapi.testclient import TestClient

from backend.main import app

pytestmark = pytest.mark.prereqai
client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
CASES = {
    "benchmark/pdfs/dpo.pdf": [("What learning rate did DPO use?", "learning rate of 1e-6"), ("What batch size was used for DPO training?", "batch size of 64"),
                               ("What value of beta was used for DPO?", "β = 0.1")],
    "heldout/pdfs/mistral-7b.pdf": [("What window size does Mistral 7B use?", "window size of W = 4096")],
    "heldout/pdfs/gqa.pdf": [("How many groups does GQA use?", "8 groups")],
}
BYLINE = re.compile(r"@|Rafailov|Archit Sharma|Chelsea Finn|Stanford University|Ainslie|Lee-Thorp|Albert Q\. Jiang|Your Language Model is Secretly")


@pytest.fixture(scope="module")
def sessions(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
        found = {}
        for pdf in CASES:
            with open(f"backend/prereqai_eval/{pdf}", "rb") as handle:
                found[pdf] = client.post("/api/prerequisites/analyze", files={"paper": ("p.pdf", handle, "application/pdf")}).json()["session_id"]
        yield found


@pytest.mark.parametrize("pdf,question,expected", [(pdf, q, e) for pdf, cases in CASES.items() for q, e in cases])
def test_the_answering_sentence_is_among_the_first_three_quotations_and_no_front_matter_is_quoted(sessions, pdf, question, expected):
    answer = client.post(f"/api/session/{sessions[pdf]}/question", json={"question": question}).json()["responses"][0]["answer"]
    quotes = re.findall(r'\d\. From section "([^"]+)", page (\d+): “(.+?)”', answer, re.DOTALL)
    assert quotes, answer[:300]
    assert any(expected in " ".join(text.split()) for _, _, text in quotes[:3]), [q[2][:80] for q in quotes]
    for section, _, text in quotes:
        assert section != "Front Matter" and not BYLINE.search(text), (section, text[:100])


def test_the_rule_matchers_still_get_the_canonical_name(sessions):
    body = client.post(f"/api/session/{sessions['benchmark/pdfs/dpo.pdf']}/question", json={"question": "What is DPO?"}).json()["responses"][0]
    assert "Direct Preference Optimization" in body["answer"]


def test_front_matter_lines_are_recognised():
    from types import SimpleNamespace

    from backend.tutor.grounding import front_matter

    paper = SimpleNamespace(metadata=SimpleNamespace(title="Direct Preference Optimization: Your Language Model is Secretly a Reward Model", author="Rafael Rafailov, Archit Sharma"))
    assert front_matter(paper, {"sentence": "Direct Preference Optimization: Your Language Model is Secretly a Reward Model Rafael Rafailov", "section": "Abstract"})
    assert front_matter(paper, {"sentence": "{rafailov,architsh}@cs.stanford.edu", "section": "Abstract"})
    assert front_matter(paper, {"sentence": "Anything at all in the first block.", "section": "Front Matter"})
    assert not front_matter(paper, {"sentence": "We use a batch size of 64 and a learning rate of 1e-6.", "section": "B DPO Implementation Details"})
