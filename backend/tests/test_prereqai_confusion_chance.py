"""A recurring confusion must beat guessing.

The old rule called (A, B) a recurring confusion from two wrong picks of B's option, but many questions draw most of their wrong options from one or two neighbouring concepts, so pure guessers were
flagged most of the time (Stochastic Processes, Optimization, Graphs and Neural Networks almost always at three answers per question). Now the picks are tested against what guessing among each
question's wrong options would give (backend/confusion_stats.py), with a Bonferroni correction over the pairs a concept can form. Simulated guessers are a property check of the test, not validation
of the diagnosis on learners."""
import random
from functools import lru_cache

import pytest

from backend import adaptive_plan, confusion_stats, learner_profile
from backend.tutor import diagnostic
from backend.tutor.quiz_session import ASKABLE

pytestmark = pytest.mark.prereqai
GUESSERS, ANSWERS_PER_QUESTION = 2000, 3


@lru_cache(maxsize=None)
def _concept(concept):
    questions = [diagnostic.question_id(concept, i) for i in range(1, len(ASKABLE[concept]) + 1)]
    served = {q: (diagnostic.options_for(q), ASKABLE[concept][i]["answer"]) for i, q in enumerate(questions)}
    origin = {q: {text: diagnostic.option_origin(text, concept) for text in served[q][0]} for q in questions}
    return questions, served, origin


def _learner(concept, rng, picker):
    questions, served, origin = _concept(concept)
    wrong, picks = {}, {}
    for q in questions:
        options, answer = served[q]
        for _ in range(ANSWERS_PER_QUESTION):
            pick = picker(rng, options, answer, origin[q])
            if pick == answer:
                continue
            wrong.setdefault(concept, {})[q] = wrong.get(concept, {}).get(q, 0) + 1
            if origin[q][pick]:
                pair = picks.setdefault((concept, origin[q][pick]), {})
                pair[q] = pair.get(q, 0) + 1
    return wrong, picks


def _guess(rng, options, answer, origins):
    return rng.choice(options)


def test_seeded_guessers_are_flagged_at_most_five_percent_of_the_time_on_every_concept():
    rates, old_rates = {}, {}
    for concept in ASKABLE:
        if concept.startswith("Math: "):
            continue
        rng = random.Random(f"guesser|{concept}")
        flagged = old = 0
        for _ in range(GUESSERS):
            wrong, picks = _learner(concept, rng, _guess)
            flagged += any(row["status"] == "recurring" for row in learner_profile.confusion_rows(wrong, picks))
            old += any(sum(found.values()) >= learner_profile.RECURRING_CONFUSION for found in picks.values())
        rates[concept], old_rates[concept] = flagged / GUESSERS, old / GUESSERS
    worst = max(rates, key=rates.get)
    assert rates[worst] <= confusion_stats.ALPHA, (worst, rates[worst])
    # what the two-pick rule did to the same guessers. Since 14 Dec 2026 an unrelated concept's misconception record is no longer traced as a confusion (diagnostic.option_origin), so fewer
    # concepts offer traced options at all and the old rule over-flags 47 of 125 concepts rather than over half; the point stands: it is far above ALPHA on a large share of them.
    assert old_rates["Optimization"] > 0.9 and sum(r > confusion_stats.ALPHA for r in old_rates.values()) > len(old_rates) / 4


def test_a_learner_who_really_confuses_two_concepts_is_flagged():
    concept, other = "Graphs", "Graph Convolution"

    def confuser(rng, options, answer, origins):  # wrong half the time, and then picks the other concept's option whenever one is shown
        if rng.random() < 0.5:
            return answer
        theirs = [text for text in options if origins[text] == other]
        return rng.choice(theirs) if theirs else rng.choice([text for text in options if text != answer])

    rng = random.Random("confuser")
    found = 0
    for _ in range(200):
        wrong, picks = _learner(concept, rng, confuser)
        found += any(row["confused_with"] == other and row["status"] == "recurring" for row in learner_profile.confusion_rows(wrong, picks))
    assert found / 200 > 0.5, found


def test_the_exact_tail_is_a_binomial_tail():
    assert confusion_stats.tail([(3, 1 / 3)], 3) == pytest.approx(1 / 27)
    assert confusion_stats.tail([(2, 0.5), (1, 0.5)], 2) == pytest.approx(0.5)
    assert confusion_stats.tail([(4, 0.2)], 0) == 1.0 and confusion_stats.tail([(2, 0.0)], 1) == 0.0


def test_two_picks_out_of_two_wrong_answers_on_a_question_whose_options_are_mostly_that_concepts_is_only_possible():
    question = "Optimization:1"
    origins = confusion_stats._wrong_origins(question)
    other = max(set(o for o in origins if o), key=origins.count)
    rows = learner_profile.confusion_rows({"Optimization": {question: 2}}, {("Optimization", other): {question: 2}})
    assert rows[0]["status"] == "possible" and rows[0]["p_value"] > rows[0]["threshold"] and rows[0]["expected"] >= 1.0


def test_a_pick_of_a_concept_the_question_no_longer_shows_is_judged_conservatively():
    assert confusion_stats.share("Backpropagation:1", "Dropout") == 0.0  # was Gradient Descent until 19 Dec 2026 (task 11): Backpropagation now builds on it, so its question may show it
    assert confusion_stats.share("Backpropagation:1", "Dropout", picked=True) == pytest.approx(1 / 3)


def test_the_adaptive_plan_words_a_possible_confusion_differently_from_a_recurring_one():
    report = {"learning_plan": [], "math_plan": [], "missing_prerequisites": []}
    question = "Optimization:1"
    other = max((o for o in confusion_stats._wrong_origins(question) if o), key=confusion_stats._wrong_origins(question).count)
    attempt = {"graded": True, "correct": False, "concept": "Optimization", "confused_with": other, "question_id": question, "confidence": "medium"}
    possible = adaptive_plan.propose(report, [attempt] * 2)["confusions"][0]
    assert possible["status"] == "possible" and "guessing could also explain" in possible["advice"]
    rare = next(q for q in ("Graphs:1", "Graphs:2", "Graphs:3") if confusion_stats.share(q, "Node Embedding") > 0)
    recurring = adaptive_plan.propose(report, [{**attempt, "concept": "Graphs", "confused_with": "Node Embedding", "question_id": rare}] * 4)["confusions"][0]
    assert recurring["status"] == "recurring" and "more often than guessing would" in recurring["advice"]
