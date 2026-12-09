import pytest

pytest.importorskip("reportlab")

from backend.prereqai_eval import table_eval  # noqa: E402


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    return table_eval.evaluate(tmp_path_factory.mktemp("tables"))


def test_synthetic_cell_f1_meets_the_bar_with_no_phantom_tables(report):
    assert report["f1"] >= 0.90, report
    assert report["phantom_tables"] == 0, report


@pytest.mark.parametrize("name", ["single", "two_column", "caption_below", "continued", "ragged"])
def test_each_layout_recovers_its_cells(report, name):
    assert report["fixtures"][name]["recall"] >= 0.9 and report["fixtures"][name]["precision"] >= 0.9, report["fixtures"][name]


@pytest.mark.parametrize("name", ["prose_only", "empty"])
def test_prose_and_empty_captions_give_no_rows(report, name):
    assert report["fixtures"][name]["phantom_tables"] == 0


def test_the_reference_is_not_taken_from_the_extractor(tmp_path):
    made = table_eval.build(tmp_path)
    assert made["single"][1][0][1][1] == ["Baseline CNN", "98.1", "81.2", "62.0"]


def test_geometry_rows_keep_provenance_and_are_marked(tmp_path):
    from types import SimpleNamespace

    from backend.parsing.table_extractor import TableExtractor

    path = table_eval.build(tmp_path)["continued"][0]
    holder = SimpleNamespace(tables=[])
    TableExtractor().extract(str(path), holder)
    table = holder.tables[0]
    assert table.source == "geometry" and table.detected and len(table.row_provenance) == len(table.rows)
    assert {p["page"] for p in table.row_provenance} == {1, 2}  # the table continues onto the second page
    assert all(len(p["bbox"]) == 4 for p in table.row_provenance)


def test_a_caption_with_no_table_keeps_empty_rows(tmp_path):
    from types import SimpleNamespace

    from backend.parsing.table_extractor import TableExtractor

    holder = SimpleNamespace(tables=[])
    TableExtractor().extract(str(table_eval.build(tmp_path)["empty"][0]), holder)
    assert [(t.label, t.rows, t.detected, t.source) for t in holder.tables] == [("6", [], False, "")]


def test_tightly_set_columns_split_at_gutters_and_real_cells_hold():
    """Mistral 7B's Table 2 has columns 4-6 points apart (narrower than the wide-gap split): gutters through the whole table split them, and the hand-transcribed real cells are recovered."""
    from backend.prereqai_eval import table_eval

    real = table_eval.evaluate_real()
    assert real["recall"] >= 0.95 and real["precision"] >= 0.95 and real["cells"] == 78
    words = [(0, 0, 20, 8, "A"), (24, 0, 44, 8, "B"), (0, 12, 20, 20, "1"), (24, 12, 44, 20, "2")]
    from backend.parsing import geometry_tables as g

    run = [g._cells(line) for line in g._lines(words)]
    assert [len(c) for c in run] == [1, 1]  # a 4-point gap is not a cell gap on its own
    assert [len(c) for c in g._gutter_refine(run, words)] == [2, 2]
