"""The claim verifier catches reversed preferences and scoped comparatives (18 Dec audit task 7): "annotators preferred A over B" against the same sentence with A and B swapped, and "performance is lower
on short inputs than on long inputs" against its mirror. The two sides are aligned by their words; the same preference, a passive or "rather than" paraphrase, and a comparison of other things stay supported.
The first two reversals are the audit's; the rest were written after the rule."""
import pytest

from backend.tutor.claim_support import CONTRADICTED, SUPPORTED, assess

pytestmark = pytest.mark.prereqai
REVERSALS = [
    ("Annotators preferred the baseline over our method.", "Annotators preferred our method over the baseline."),
    ("Performance is lower on short inputs than on long inputs.", "Performance is lower on long inputs than on short inputs."),
    ("Raters preferred the SFT summaries to the PPO summaries.", "Raters preferred the PPO summaries to the SFT summaries."),
    ("Humans favored DPO outputs over PPO outputs.", "Humans favored PPO outputs over DPO outputs."),
    ("The chosen response is preferred over the rejected response.", "The rejected response is preferred over the chosen response."),
    ("Accuracy is higher on easy questions than on hard questions.", "Accuracy is higher on hard questions than on easy questions."),
    ("Latency is lower for small batches than for large batches.", "Latency is lower for large batches than for small batches."),
    ("Annotators chose the longer answer rather than the shorter answer.", "Annotators chose the shorter answer rather than the longer answer."),
    ("Loss is smaller on the training set than on the validation set.", "Loss is smaller on the validation set than on the training set."),
    ("Evaluators picked GPT-4 over Claude on coding tasks.", "Evaluators picked Claude over GPT-4 on coding tasks."),
    ("Performance is worse on long inputs than on short inputs.", "Performance is better on long inputs than on short inputs."),
]
CONTROLS = [
    ("Annotators preferred our method over the baseline.", "Annotators preferred our method over the baseline."),
    ("Annotators preferred our method to the baseline.", "Annotators preferred our method over the baseline in most comparisons."),
    ("Our method was preferred over the baseline by annotators.", "Annotators preferred our method over the baseline."),
    ("Performance is lower on long inputs than on short inputs.", "Performance is lower on long inputs than on short inputs."),
    ("Performance is higher on short inputs than on long inputs.", "Performance is lower on long inputs than on short inputs."),
    ("Accuracy is higher on easy questions than on hard questions.", "Accuracy is higher on easy questions than on hard questions, as expected."),
    ("Latency is lower for small batches than for large batches.", "Latency is lower for small batches than for large batches on every GPU."),
    ("Humans favored DPO outputs over PPO outputs.", "Humans favored DPO outputs over PPO outputs at every temperature."),
    ("Raters preferred the SFT summaries to the PPO summaries.", "Raters preferred the SFT summaries to the PPO summaries."),
    ("Evaluators picked GPT-4 over Claude on coding tasks.", "Evaluators picked GPT-4 over Claude on coding tasks."),
]


@pytest.mark.parametrize("claim, passage", REVERSALS)
def test_a_preference_or_scoped_comparison_with_its_sides_swapped_is_contradicted(claim, passage):
    result = assess(claim, [passage])[0]
    assert result["verdict"] == CONTRADICTED, result


@pytest.mark.parametrize("claim, passage", CONTROLS)
def test_the_same_preference_or_comparison_stays_supported(claim, passage):
    result = assess(claim, [passage])[0]
    assert result["verdict"] == SUPPORTED, result
