"""Cross-domain aliases: the HPC "Message Passing Interface" is not the graph-network concept "Message Passing", the wider negative-control corpus stays clean, and real graph-network papers keep their concepts."""
import pytest

from backend.prereqai_eval import gate, negative_controls as nc

pytestmark = pytest.mark.prereqai
NEW = ("hpc-mpi", "distributed-actors", "os-kernel", "thermodynamics", "database-pooling", "signal-filters", "graph-theory", "cooking")


def test_the_reproduced_hpc_mpi_paper_yields_no_message_passing_concept():
    report = nc.evaluate({name: nc.CONTROLS[name] for name in ("hpc-mpi", "distributed-actors")})
    assert report["clean"] == 1.0 and all(not row["concepts"] and not row["prerequisites"] for row in report["controls"].values())


def test_the_expanded_negative_corpus_is_larger_and_every_control_is_clean():
    assert len(nc.CONTROLS) >= 20 and set(NEW) <= set(nc.CONTROLS)
    report = nc.evaluate()
    assert report["clean"] == 1.0, {k: v for k, v in report["controls"].items() if v["concepts"] or v["prerequisites"]}


def test_graph_network_papers_keep_message_passing_and_their_prerequisites():
    report = nc.evaluate({name: nc.POSITIVE_CONTROLS[name] for name in ("gnn-short", "gnn-bare-alias")})["controls"]
    for name, row in report.items():
        assert {"Message Passing", "Graph Neural Network"} <= set(row["concepts"]) and "Graphs" in row["prerequisites"], (name, row)


def test_the_existing_machine_learning_positive_is_unchanged():
    row = nc.evaluate(nc.POSITIVE_CONTROLS)["controls"]["ml-short"]
    assert {"Backpropagation", "Dropout"} <= set(row["concepts"])


def test_message_passing_is_declared_ambiguous_with_technical_phrases_and_cues():
    from backend.concepts.concept_registry import ConceptRegistry

    concept = next(c for c in ConceptRegistry().all() if c.name == "Message Passing")
    assert concept.ambiguous and concept.technical and concept.context
    import re

    assert not any(re.search(p, "the message passing interface") for p in concept.technical) and any(re.search(p, "message passing neural network") for p in concept.technical)


def test_the_gate_still_reports_the_negative_controls_as_clean():
    checks = []
    gate.negative_control_checks(checks, {"clean_share": 1.0})
    assert checks[0]["value"] == 1.0 and checks[0]["passed"] and checks[0]["n"] >= 20
