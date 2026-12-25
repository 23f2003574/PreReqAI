from backend.models import (
    Paper,
    StudyProgress,
)


class StudyProgressTracker:
    """
    Initializes progress tracking for the
    learning plan: every planned concept, including those with no curated resource.
    """

    def initialize(
        self,
        paper: Paper,
    ) -> Paper:

        paper.study_progress.clear()

        for plan_step in paper.learning_plan:

            paper.study_progress.append(

                StudyProgress(

                    concept=plan_step.concept,

                    completed=False,

                    progress_percent=0,
                )
            )

        from backend import math_plan

        try:
            steps = math_plan.paper_steps(paper)
        except Exception:  # noqa: BLE001 - a paper whose equations cannot be analysed has no mathematics steps
            steps = []
        for step in steps:  # the mathematics steps the plan schedules are progress items too, so progress, readiness, the plan file and the page count the same steps

            paper.study_progress.append(StudyProgress(concept=step["concept"], completed=False, progress_percent=0))

        return paper

    def complete(
        self,
        paper: Paper,
        concept: str,
    ) -> Paper:

        for progress in paper.study_progress:

            if progress.concept == concept:

                progress.completed = True

                progress.progress_percent = 100

        return paper

    def reset(
        self,
        paper: Paper,
        concept: str,
    ) -> Paper:
        """Undo `complete`: the concept goes back to not studied."""

        for progress in paper.study_progress:

            if progress.concept == concept:

                progress.completed = False

                progress.progress_percent = 0

        return paper
