"""Python 3.14 makes forkserver the default multiprocessing start method on POSIX (it was fork). The cross-process lock must hold whichever method starts the processes."""
import multiprocessing
import sys

import pytest

from backend.filelock import locked

pytestmark = pytest.mark.prereqai


def _bump(path, times):
    from pathlib import Path

    target = Path(path)
    for _ in range(times):
        with locked(target):
            target.write_text(str(int(target.read_text() or "0") + 1))


@pytest.mark.parametrize("method", [m for m in ("spawn", "forkserver", "fork") if m in multiprocessing.get_all_start_methods()])
def test_the_lock_keeps_every_update_under_each_start_method(tmp_path, method):
    if method == "fork" and sys.version_info >= (3, 12):
        pytest.skip("fork from a multi-threaded test process is deprecated; spawn and forkserver cover the 3.14 default")
    target = tmp_path / "counter.txt"
    target.write_text("0")
    context = multiprocessing.get_context(method)
    workers = [context.Process(target=_bump, args=(str(target), 25)) for _ in range(4)]
    [w.start() for w in workers]
    [w.join(120) for w in workers]
    assert all(w.exitcode == 0 for w in workers) and int(target.read_text()) == 100


def test_the_default_start_method_is_one_the_code_supports():
    assert multiprocessing.get_start_method(allow_none=True) in (None, "fork", "spawn", "forkserver")
