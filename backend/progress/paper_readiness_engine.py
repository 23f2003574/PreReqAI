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

        optional = {
            item.concept
            for item in getattr(paper, "prerequisites", None) or []
            if getattr(item, "importance", "") == "supporting"
        }  # supporting steps are recommended, not required to be ready to read

        required = [
            progress for progress in paper.study_progress
            if progress.concept not in optional
        ]

        if not required:  # nothing is marked essential: every step stays required, so an unstudied plan is never "ready"

            optional = set()

            required = list(paper.study_progress)

        optional_left = sum(
            not progress.completed for progress in paper.study_progress
            if progress.concept in optional
        )

        if total:

            percent = round(
                completed / total * 100
            )

        ready = all(progress.completed for progress in paper.study_progress)  # every planned step is still required (the learner journeys assert it); supporting steps are only reported in optional_remaining, so the page can say which remaining steps are recommended rather than essential

        paper.readiness = PaperReadiness(

            progress_percent=percent,

            ready_to_read=ready,

            completed_concepts=completed,

            total_concepts=total,

            optional_remaining=optional_left,

            status=(
                "Ready to Read"
                if ready
                else "Preparation Required"
            ),
        )

        return paper
