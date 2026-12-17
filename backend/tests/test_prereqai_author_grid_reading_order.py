"""A centred author grid under a one-column title is not read as three columns of text (17 Dec audit task 7): on the DPO paper the old reading moved the Abstract heading
into the author block, so "Abstract" held the Introduction and "Front Matter" held the abstract. Real two- and three-column pages keep their reading order."""
import fitz
import pytest

from backend.ingestion.pdf_ingestion_engine import _page_text
from backend.platform import platform
from backend.session import session_manager

pytestmark = pytest.mark.prereqai
DPO = "backend/prereqai_eval/benchmark/pdfs/dpo.pdf"
AUTHORS = ("Rafailov", "Archit Sharma", "Eric Mitchell", "Stefano Ermon", "Manning", "Chelsea Finn", "Stanford University", "stanford.edu")


@pytest.fixture(scope="module")
def dpo(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PREREQAI_SESSION_DIR", str(tmp_path_factory.mktemp("sessions")))
        yield session_manager.get(platform.analyze(DPO)["session_id"])


def _section(session, title):
    return next(s for s in session.paper.sections if s.title.split(" ", 1)[-1] == title or s.title == title)


def test_dpo_abstract_and_introduction_carry_their_own_text_without_author_names(dpo):
    abstract, introduction = _section(dpo, "Abstract"), _section(dpo, "Introduction")
    assert " ".join(abstract.content.split()).startswith("While large-scale unsupervised language models (LMs) learn broad world")
    assert " ".join(introduction.content.split()).startswith("Large unsupervised language models (LMs) trained on very large datasets")
    for name in AUTHORS:
        assert name not in abstract.content and name not in introduction.content, name


def test_the_dpo_first_page_keeps_the_extracted_order():
    page = fitz.open(DPO)[0]
    text = _page_text(page)
    assert text.index("Chelsea Finn") < text.index("stanford.edu") < text.index("Abstract") < text.index("While large-scale")
    assert " ".join(text.split()) == " ".join(page.get_text("text").split())  # the raw extraction order was already right


def _grid(names):
    """A centred byline grid as in DPO: names at staggered left edges in three groups, the middle names straddling the page centre, an affiliation line, then a centred heading."""
    page = fitz.open().new_page()
    page.insert_text((150, 60), "A Title That Is Centred On The Page", fontsize=12)
    for row, line in enumerate(names):
        for column, (x, name) in enumerate(zip((150, 270, 400), line)):
            page.insert_text((x + 9 * ((row + column) % 3), 100 + 20 * row), name, fontsize=10)
    page.insert_text((250, 150), "Example University", fontsize=10)
    page.insert_text((286, 175), "Abstract", fontsize=11)
    return page


def test_a_staggered_byline_grid_is_not_read_column_by_column_but_aligned_columns_still_are():
    text = _page_text(_grid([("Ann Lee", "Bo Kimballson", "Cy Moe"), ("Di Roe", "Ed Poesmithson", "Flo Ng")])).split()
    assert text[-1] == "Abstract" and text.index("Ann") < text.index("Bo") < text.index("Cy") < text.index("Di")  # row by row, as written
    page = fitz.open().new_page()
    for row in range(4):
        for x in (72, 230, 390):
            page.insert_text((x, 100 + 14 * row), f"x{x}r{row}", fontsize=10)
    assert _page_text(page).split() == [f"x{x}r{r}" for x in (72, 230, 390) for r in range(4)]  # genuine aligned three columns are still read column by column


def test_the_chain_of_thought_byline_grid_keeps_its_order_too():
    text = _page_text(fitz.open("backend/prereqai_eval/benchmark/pdfs/chain-of-thought.pdf")[0])
    assert text.index("Jason Wei") < text.index("Denny Zhou") < text.index("@google.com") < text.index("Abstract") < text.index("We explore how generating")
