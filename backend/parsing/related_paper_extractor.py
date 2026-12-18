from backend.models import Paper, RelatedPaper

from .reference_metadata_parser import (
    ReferenceMetadataParser,
    vocabulary,
)


class RelatedPaperExtractor:
    """
    Derives related papers from the paper's own
    bibliography. Every related paper here is
    "cites" by construction (the only relationship
    this data can honestly support) — richer
    relationships (extends/inspired by/competes
    with) and real similarity scoring need an
    external literature source this project
    doesn't have yet.
    """

    def __init__(self):

        self.metadata_parser = (
            ReferenceMetadataParser()
        )

    @staticmethod
    def _body_words(paper: Paper) -> dict | None:
        """The words of the pages with those of the bibliography taken out: the entries being repaired must not vouch for their own spelling."""
        words = vocabulary(" ".join(page.text for page in getattr(paper, "pages", None) or []))
        for word, count in vocabulary(" ".join(ref.raw_text for ref in paper.references)).items():
            if word in words:
                words[word] -= count
                if words[word] <= 0:
                    del words[word]
        return words or None

    def extract(
        self,
        paper: Paper,
    ) -> Paper:

        words = self._body_words(paper)  # the paper's own spelling repairs a wrapped word or a lower-cased title word
        related_papers = []

        for reference in paper.references:

            metadata = self.metadata_parser.parse(
                reference.raw_text,
                words,
            )

            related_papers.append(
                RelatedPaper(
                    reference_number=(
                        reference.reference_number
                    ),
                    title=(
                        metadata["title"]
                        or reference.raw_text
                    ),
                    authors=metadata["authors"],
                    year=metadata["year"],
                    relationship="cites",
                    similarity_score=None,
                    venue=metadata.get("venue", ""),
                    arxiv_id=metadata.get("arxiv_id"),
                    doi=metadata.get("doi"),
                )
            )

        paper.related_papers = related_papers

        return paper
