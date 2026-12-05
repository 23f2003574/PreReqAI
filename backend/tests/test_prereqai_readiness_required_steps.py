from backend.models import Paper, Prerequisite, StudyProgress
from backend.progress import PaperReadinessEngine


def _paper(done_essential, done_supporting):
    paper = Paper(source_path="p.pdf", metadata=None)
    paper.prerequisites = [
        Prerequisite("Probability", "r", 0.9, importance="essential"),
        Prerequisite("Optimization", "r", 0.2, importance="supporting"),
    ]
    paper.study_progress.extend([
        StudyProgress("Probability", done_essential, 100 if done_essential else 0),
        StudyProgress("Optimization", done_supporting, 100 if done_supporting else 0),
    ])
    return PaperReadinessEngine().evaluate(paper).readiness


def test_supporting_steps_still_block_readiness_but_are_reported_as_optional():
    ready = _paper(True, False)
    assert ready.ready_to_read is False and ready.progress_percent == 50
    assert ready.optional_remaining == 1 and ready.total_concepts == 2


def test_missing_essential_step_still_blocks():
    blocked = _paper(False, True)
    assert blocked.ready_to_read is False and blocked.progress_percent == 50
    assert blocked.optional_remaining == 0


def test_a_plan_with_no_essential_step_keeps_every_step_required():
    paper = Paper(source_path="p.pdf", metadata=None)
    paper.prerequisites = [Prerequisite("Graphs", "r", 0.3, importance="supporting")]
    paper.study_progress.append(StudyProgress("Graphs", False, 0))
    readiness = PaperReadinessEngine().evaluate(paper).readiness
    assert readiness.ready_to_read is False and readiness.optional_remaining == 0
