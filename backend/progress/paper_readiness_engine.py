from backend.models import (
    Paper,
    PaperReadiness,
)


def _maths_left(paper) -> int:
    """How many of the paper's mathematics steps (backend/math_plan.py) are not marked studied (25 Dec 2026): the plan schedules them and the study time counts them, so the paper is
    not ready to read while one is left. A marked step is a study-progress item of its own (prereqai_platform._set_concept_studied)."""
    from backend import math_plan

    marked = {progress.concept for progress in paper.study_progress}
    try:
        steps = math_plan.paper_steps(paper)
    except Exception:  # noqa: BLE001 - a paper whose equations cannot be analysed has no mathematics steps to wait for
        return 0
    return sum(1 for step in steps if step["concept"] not in marked)


class PaperReadinessEngine:
    """
    Evaluates whether a learner is ready
    to begin reading the research paper.
    """

    def evaluate(
        self,
        paper: Paper,
    ) -> Paper:

        maths_left = _maths_left(paper)
        total = len(
            paper.study_progress
        ) + maths_left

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

        ready = all(progress.completed for progress in paper.study_progress) and not maths_left  # every planned step is still required (the learner journeys assert it); supporting steps are only reported in optional_remaining, so the page can say which remaining steps are recommended rather than essential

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
