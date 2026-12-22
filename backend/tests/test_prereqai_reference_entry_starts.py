"""Author-year bibliographies split at every entry: single authors ("Yann LeCun. 1998."), groups ("BIG-bench collaboration. 2021.") and names with accents, including the separate accent
marks some PDFs print ("Marasovi\u00b4c", "Pi\u02dbekos"), start a new entry. Before, Chain-of-Thought had 4 of 82 references holding two works and later numbers shifted (23 Dec 2026)."""
import re

import pytest

from backend.parsing.reference_extractor import author_year_entries
from backend.platform import platform
from backend.session import session_manager

pytestmark = pytest.mark.prereqai
ACL = """Dzmitry Bahdanau, Kyunghyun Cho, and Yoshua Bengio. 2015. Neural machine translation by jointly learning to align and translate. In ICLR.
Jacob Devlin, Ming-Wei Chang, Kenton Lee, and Kristina Toutanova. 2019. BERT: Pre-training of deep bidirectional transformers for language understanding. In NAACL.
Sepp Hochreiter and Jurgen Schmidhuber. 1997. Long short-term memory. Neural Computation, 9(8):1735-1780.
Diederik P. Kingma and Jimmy Ba. 2015. Adam: A method for stochastic optimization. In ICLR.
Yann LeCun. 1998. Gradient-based learning applied to document recognition. Proceedings of the IEEE.
BIG-bench collaboration. 2021. Beyond the imitation game: Measuring and extrapolating the capabilities of language models. In preparation.
Ana Marasovi\u00b4c, Iz Beltagy, Doug Downey, and Matthew E Peters. 2022. Few-shot self-rationalization with natural language prompts. In NAACL Findings.
Piotr Pi\u02dbekos, Mateusz Malinowski, and Henryk Michalewski. 2021. Measuring and improving BERT's mathematical abilities. In ACL.
Ashish Vaswani, Noam Shazeer, and Niki Parmar. 2017. Attention is all you need. In NeurIPS."""


def test_every_work_of_the_acl_sample_is_its_own_entry():
    entries = author_year_entries(ACL)
    assert len(entries) == 9 and [text.split(".")[0] for _, text in entries][4:6] == ["Yann LeCun", "BIG-bench collaboration"]
    assert all(len(re.findall(r"\. (?:19|20)\d\d\. ", text)) == 1 for _, text in entries)


def test_wrapped_lines_and_titles_that_look_like_names_stay_in_their_entry():
    text = ("Jason Wei, Xuezhi Wang, and Denny Zhou. 2022. Chain of thought prompting elicits reasoning in large\nlanguage models. In NeurIPS.\n"
            "Tom Brown, Benjamin Mann, and Nick Ryder. 2020. Language models are few-shot learners.\nIn NeurIPS. Curran Associates. 2020.\n"
            "Alec Radford, Jeff Wu, and Rewon Child. 2019. Language models are unsupervised multitask learners.\nOpenAI Blog. 1(8):9.\n"
            "Colin Raffel, Noam Shazeer, and Adam Roberts. 2020. Exploring the limits of transfer learning.\nJMLR.\n"
            "Hugo Touvron, Thibaut Lavril, and Gautier Izacard. 2023. LLaMA: Open and efficient foundation language models.\narXiv preprint arXiv:2302.13971.\n")
    entries = author_year_entries(text)
    assert len(entries) == 5 and "Curran Associates. 2020." in entries[1][1]


def test_a_sentence_ending_inside_an_entry_does_not_split_it():
    text = ACL.replace("In NAACL.\nYann", "In NAACL. Volume 1.\nYann")
    assert len(author_year_entries(text)) == 9


@pytest.fixture(scope="module")
def cot(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
    session_manager.sessions.clear()
    yield session_manager.get(platform.analyze("backend/prereqai_eval/benchmark/pdfs/chain-of-thought.pdf")["session_id"]).paper
    session_manager.sessions.clear()
    patch.undo()


def test_no_chain_of_thought_reference_holds_two_works(cot):
    merged = [r.reference_number for r in cot.references if len(re.findall(r"\. (?:19|20)\d\d[a-z]?\. ", r.raw_text)) > 1]
    assert merged == [] and len(cot.references) == 86


def test_each_chain_of_thought_reference_has_a_year_and_numbers_run_in_order(cot):
    assert all(re.search(r"\b(?:19|20)\d\d", r.raw_text) for r in cot.references)
    assert [r.reference_number for r in cot.references] == list(range(1, len(cot.references) + 1))
    starts = [r.raw_text.split(",")[0].split(".")[0] for r in cot.references]
    assert "BIG-bench collaboration" in starts and any(s.startswith("Ana Marasovi") for s in starts) and any(s.startswith("Piotr Pi") for s in starts)
