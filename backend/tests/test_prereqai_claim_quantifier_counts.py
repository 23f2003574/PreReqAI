"""The claim verifier catches a quantifier against an exact count (18 Dec audit task 11): "most experts are active" against "only two experts are active" (or "2 of 8 experts"), and "only a few" against
"most" or "7 of 8". The counted noun must be the same; "only N" with N up to three and "N of M" up to one half are few, "most" and "N of M" from three quarters are many. The first reversal is the audit's.
Controls: the same quantifier, a matching count, and a quantifier about another noun stay supported."""
import pytest

from backend.tutor.claim_support import CONTRADICTED, SUPPORTED, assess

pytestmark = pytest.mark.prereqai
REVERSALS = [("Most experts are active for each token.","Only two experts are active for each token."),
("The majority of experts are active for each token.","Just two experts are active for each token."),
("Nearly all layers use attention in this network.","Only three layers use attention in this network."),
("Most heads are shared across the groups in this model.","Only 2 of 8 heads are shared across the groups in this model."),
("Most annotators agreed on the preferred answer.","Only a few annotators agreed on the preferred answer."),
("Almost all tokens are routed to one expert in this layer.","Only 1 of 8 tokens is routed to one expert in this layer."),
("Only a few experts handle each token in this layer.","Most experts handle each token in this layer."),
("Only two layers use attention in this network.","Nearly all layers use attention in this network."),
("Only a few annotators agreed on the preferred answer.","7 of 8 annotators agreed on the preferred answer."),
("The majority of tokens use the cache in this model.","Merely four tokens use the cache in this model, only two tokens at a time.")]
CONTROLS = [("Most experts are active for each token.","Most experts are active for each token."),
("Two experts are active for each token.","Only two experts are active for each token."),
("Only two experts are active for each token.","Only two experts are active for each token."),
("Only a few experts are active for each token.","Only two experts are active for each token."),
("Most annotators agreed on the preferred answer.","7 of 8 annotators agreed on the preferred answer."),
("Most annotators agreed on the preferred answer.","Nearly all annotators agreed on the preferred answer."),
("Only a few annotators agreed on the preferred answer.","Only 2 of 8 annotators agreed on the preferred answer."),
("Most heads are shared in this model.","Only two experts are active, and most heads are shared in this model."),

    ("Only two experts are active for each token.","Only 2 experts are active for each token."),
    ("Most layers use attention in this network.","Most layers use attention in this network, as in the baseline."),
]


@pytest.mark.parametrize("claim, passage", REVERSALS)
def test_most_against_a_few_and_a_few_against_most_is_contradicted(claim, passage):
    result = assess(claim, [passage])[0]
    assert result["verdict"] == CONTRADICTED, result


@pytest.mark.parametrize("claim, passage", CONTROLS)
def test_a_matching_quantifier_or_count_stays_supported(claim, passage):
    result = assess(claim, [passage])[0]
    assert result["verdict"] == SUPPORTED, result
