from backend.models import (
    Paper,
    PaperReadiness,
)


class PaperReadinessEngine:
    """
    Evaluates whether a learner is ready
    to begin reading the research paper.
    """

    def evaluate(
        self,
        paper: Paper,
    ) -> Paper:

        total = len(
            paper.study_progress
        )

        completed = sum(

            progress.completed

            for progress
            in paper.study_progress
        )

        if not total and not getattr(paper, "concepts", None):  # no concept detected: there is no plan to have completed, so readiness is not assessed (a paper whose prerequisites are all known IS ready)

            paper.readiness = PaperReadiness(

                progress_percent=None,

                ready_to_read=None,

                completed_concepts=0,

                total_concepts=0,

                status="Not assessed",

                reason="no_concepts_detected",
            )

            return paper

        percent = 100

        if total:

            percent = round(
                completed / total * 100
            )

        ready = percent >= 100

        paper.readiness = PaperReadiness(

            progress_percent=percent,

            ready_to_read=ready,

            completed_concepts=completed,

            total_concepts=total,

            status=(
                "Ready to Read"
                if ready
                else "Preparation Required"
            ),
        )

        return paper
