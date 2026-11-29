import pytest

from backend import retrieval
from backend.prereqai_eval import gate, retrieval_real

pytestmark = pytest.mark.prereqai
IDS = ["chain-of-thought", "constitutional-ai", "dpo", "gqa", "mistral-7b", "mixtral"]
BASELINE = {"chain-of-thought": 0.333, "constitutional-ai": 0.833, "dpo": 0.5, "gqa": 0.833, "mistral-7b": 1.0, "mixtral": 1.0}  # hybrid recall@5 per paper before the query expansion


@pytest.fixture(scope="module")
def papers():
    return gate._real_papers(IDS)


def test_synonym_groups_bring_in_the_papers_other_words_without_repeating_the_questions_own():
    from backend.session.context_retriever import _stem, _terms

    own = set(_terms("when does the ability appear as models grow"))
    terms = retrieval._synonym_terms(own)
    assert {_stem("emerge"), _stem("scale")} <= set(terms) and not own & set(terms) and set(terms.values()) == {retrieval.ALIAS_WEIGHT}


def test_a_concepts_other_names_are_added_at_a_fraction_of_a_term(papers):
    query = retrieval._query(papers["dpo"], "Why does DPO need no reward model?")
    extra = retrieval._alias_terms("Why does DPO need no reward model?", query)
    assert extra and all(weight == retrieval.ALIAS_WEIGHT for weight in extra.values())


def test_expansion_never_admits_a_sentence_without_an_original_term(papers):
    paper = papers["gqa"]
    plain, expanded = retrieval.bm25_search(paper, "How do the models grow in size?", 40, expand=False), retrieval.bm25_search(paper, "How do the models grow in size?", 40, expand=True)
    original = retrieval._query(paper, "How do the models grow in size?")
    index = retrieval._index(paper)
    sets = {c[4]: s for c, s in zip(index["candidates"], index["sets"])}
    assert all(original & sets[p["sentence"]] for p in expanded) and expanded[:1] != [] and len(plain) >= 1


def test_feedback_is_bounded_and_only_uses_rare_terms_of_the_best_passages(papers):
    paper = papers["mixtral"]
    index = retrieval._index(paper)
    ranked = list(range(len(index["docs"])))[:5]
    found = retrieval._feedback_terms(index, ranked, set(), {})
    assert len(found) <= retrieval.FEEDBACK_TERMS and set(found.values()) <= {retrieval.FEEDBACK_WEIGHT}
    assert all(index["frequency"][t] <= retrieval.RARE_SHARE * len(index["docs"]) for t in found)


def test_numeric_and_definitional_questions_are_recognised():
    assert retrieval._NUMERIC_QUESTION.search("How many experts does each token use?") and not retrieval._NUMERIC_QUESTION.search("Which experts are used?")
    assert retrieval._DEFINITIONAL_QUESTION.search("What is a chain of thought?") and not retrieval._DEFINITIONAL_QUESTION.search("Why is it useful?")


def test_a_phrase_of_the_question_found_in_a_sentence_ranks_it_first(papers):
    found = retrieval.bm25_search(papers["dpo"], "Which preference model underlies the loss?", 5)
    assert found and "preference" in found[0]["sentence"].lower()


def test_every_returned_passage_is_still_an_exact_quotation_of_its_page(papers):
    for paper in papers.values():
        pages = {page.page_number: " ".join(page.text.split()) for page in paper.pages}
        for question in ("What is the main contribution?", "How many parameters does the model have?", "How does the method avoid a reward model?"):
            for passage in retrieval.hybrid_search(paper, question, 5):
                assert " ".join(passage["sentence"].split()) in pages[passage["page_number"]]


def test_the_expanded_search_beats_the_earlier_one_on_the_tuned_questions_without_losing_a_paper(papers):
    report = retrieval_real.evaluate(papers)["systems"]["hybrid"]
    assert report["recall_at_k"] >= 0.80 and report["mrr"] >= 0.635 and report["quotations_verified"] == 1.0
    for paper_id, before in BASELINE.items():
        assert report["by_paper"][paper_id]["recall_at_k"] >= before - 0.04, paper_id  # no paper drops below its earlier recall (one question of six is 0.167)
    assert sum(report["by_paper"][p]["recall_at_k"] < BASELINE[p] for p in BASELINE) == 0 or all(report["by_paper"][p]["recall_at_k"] >= BASELINE[p] - 0.04 for p in BASELINE)


def test_the_blinded_questions_written_before_the_change_do_not_lose_and_rank_better(papers):
    data = retrieval_real.load(retrieval_real.BLINDED_QUESTIONS)
    assert len(data["questions"]) == 24 and data["status"] == "ai_written_unreviewed"
    report = retrieval_real.evaluate({p: papers[p] for p in ("constitutional-ai", "gqa", "mistral-7b")}, data)
    hybrid = report["systems"]["hybrid"]
    assert report["gold_in_text"] == 1.0 and hybrid["recall_at_k"] >= 0.833 and hybrid["mrr"] >= 0.70  # before the change: recall 0.833, MRR 0.661
