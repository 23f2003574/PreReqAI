"""The claim verifier binds a number to its qualifier (18 Dec audit task 10): "7B parameters in total" against "7B active parameters but 47B in total" gives the active figure as the total, and is
contradicted; the figure a sentence does give that qualifier ("47B in total") stays supported, which also repairs "47B in total" being read as a bare 47 and "parameters" being counted only as "active
parameters". Qualifiers are the words written beside the number (active, total, overall, per <unit>, peak, average, maximum, minimum). The first reversal is the audit's."""
import pytest

from backend.tutor.claim_support import CONTRADICTED, SUPPORTED, assess

pytestmark = pytest.mark.prereqai
REVERSALS = [("The model has 7B parameters in total.","The model has 7B active parameters but 47B in total."),
("Mixtral has 13B total parameters.","Mixtral has 47B total parameters but uses 13B active parameters per token."),
("Mixtral uses 47B active parameters per token.","Mixtral has 47B total parameters but uses 13B active parameters per token."),
("Training used 8 GPUs in total.","Training used 64 GPUs in total and 8 GPUs per node."),
("The maximum context length is 8192 tokens.","The minimum context length is 512 tokens and the maximum context length is 32768 tokens."),
("The sparse model has 13B parameters overall.","The sparse model has 47B parameters overall and 13B active parameters."),
("The average score is 71 on the benchmark.","The best score is 71 and the average score is 64 on the benchmark."),
("The model has 7B active parameters per token.","The model has 7B parameters in total, and 2B active parameters per token."),
("The batch has 256 sequences per step in total.","The batch has 1024 sequences in total and 256 sequences per step.")]
CONTROLS = [("The model has 47B parameters in total.","The model has 7B active parameters but 47B in total."),
("The model has 13B active parameters.","The model has 13B active parameters but 47B in total."),
("Mixtral has 47B total parameters.","Mixtral has 47B total parameters but uses 13B active parameters per token."),
("Mixtral uses 13B active parameters per token.","Mixtral has 47B total parameters but uses 13B active parameters per token."),
("Training used 64 GPUs in total.","Training used 64 GPUs in total and 8 GPUs per node."),
("The peak learning rate is 3e-4.","The peak learning rate is 3e-4 and the final learning rate is 1e-4."),
("The model has 47B parameters.","The model has 47B parameters in total, of which 13B are active."),
("The model has 13B parameters.","The model has 13B parameters and 47B in total."),
("The average score is 64 on the benchmark.","The best score is 71 and the average score is 64 on the benchmark."),
("The model has 7B parameters in total.","The model has 7B parameters in total."),]


@pytest.mark.parametrize("claim, passage", REVERSALS)
def test_a_number_given_the_qualifier_of_another_number_is_contradicted(claim, passage):
    result = assess(claim, [passage])[0]
    assert result["verdict"] == CONTRADICTED, result


@pytest.mark.parametrize("claim, passage", CONTROLS)
def test_a_number_with_the_qualifier_the_passage_gives_it_stays_supported(claim, passage):
    result = assess(claim, [passage])[0]
    assert result["verdict"] == SUPPORTED, result
