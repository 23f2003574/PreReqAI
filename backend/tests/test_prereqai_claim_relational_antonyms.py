"""The claim verifier catches relational antonyms (18 Dec audit task 9): "performance is independent of model size" against "performance scales with model size", "the gains disappear" against "the gains
appear", and the other opposed relations of the table in claim_support (converge/diverge, enable/disable, include/exclude, tied/untied, frozen/trainable, deterministic/stochastic, online/offline, accept/reject).
The first two reversals are the audit's. Eleven controls (the same relation, a synonym of it, or a sentence that uses both) stay supported."""
import pytest

from backend.tutor.claim_support import CONTRADICTED, SUPPORTED, assess

pytestmark = pytest.mark.prereqai
REVERSALS = [("Performance is independent of model size.","Performance scales with model size."),
("The gains disappear when the model is large.","The gains appear only when the model is large."),
("The training loss converges on this benchmark task.","The training loss diverges on this benchmark task."),
("The new method allows batching of long sequences.","The new method disables batching of long sequences."),
("The tokenizer vocabulary excludes rare words entirely.","The tokenizer vocabulary includes rare words entirely."),
("The input embeddings are tied to the output layer.","The input embeddings are untied from the output layer."),
("The encoder is frozen during fine-tuning stage.","The encoder is trainable during fine-tuning stage."),
("The decoding sampler is deterministic at inference.","The decoding sampler is stochastic at inference."),
("The training procedure is online with fresh samples.","The training procedure is offline with fresh samples."),
("The final score is unaffected by sequence length.","The final score depends on sequence length."),
("The reward model rejects the longer response.","The reward model accepts the longer response.")]
CONTROLS = [("Performance scales with model size.","Performance scales with model size."),
("Performance is independent of model size.","Performance is unaffected by model size."),
("The gains appear when the model is large.","The gains appear only when the model is large."),
("The training loss converges on this benchmark task.","The training loss converged on this benchmark task."),
("The tokenizer vocabulary includes rare words entirely.","The tokenizer vocabulary contains rare words entirely."),
("The encoder is frozen during fine-tuning stage.","The encoder is frozen during fine-tuning stage."),
("The decoding sampler is deterministic at inference.","The decoding sampler is deterministic at inference."),
("The training procedure is online with fresh samples.","The training procedure is online with fresh samples and on-policy."),
("The final score depends on sequence length.","The final score is affected by sequence length."),
("The input embeddings are shared across all layers.","The input embeddings are shared across all layers."),
("The model generalizes to new unseen tasks.","The model transfers to new unseen tasks.")]


@pytest.mark.parametrize("claim, passage", REVERSALS)
def test_a_relation_used_where_the_passage_uses_its_opposite_is_contradicted(claim, passage):
    result = assess(claim, [passage])[0]
    assert result["verdict"] == CONTRADICTED, result


@pytest.mark.parametrize("claim, passage", CONTROLS)
def test_the_same_relation_or_a_synonym_stays_supported(claim, passage):
    result = assess(claim, [passage])[0]
    assert result["verdict"] == SUPPORTED, result


def test_a_sentence_that_uses_both_relations_is_not_read_as_one_of_them():
    result = assess("The encoder is frozen during fine-tuning stage.", ["The encoder is frozen while the head is trainable during fine-tuning stage."])[0]
    assert result["verdict"] == SUPPORTED, result
