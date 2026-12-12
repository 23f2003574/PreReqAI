"""Equal sets give equal session files: the codec writes a set's items in a canonical order, not in iteration order, which depends on the process's string hash seed and on insertion order.

Before, a legacy pickle holding a set failed its migration check ("the JSON does not reproduce the session") in about 4% of processes (PYTHONHASHSEED 24, 46, 64, ... of 0-199), so the old pickle file was kept, and two
saves of the same session could differ byte for byte."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from backend.session import session_codec

pytestmark = pytest.mark.prereqai
ROOT = Path(__file__).resolve().parents[2]
WORDS = [f"concept-{n}" for n in range(60)]  # enough items that some share a hash slot in every process, so insertion order shows in iteration order


def test_a_set_encodes_the_same_whatever_order_it_was_built_in():
    forward, backward = set(WORDS), set(reversed(WORDS))
    assert session_codec.encode(forward) == session_codec.encode(backward)
    assert session_codec.encode(frozenset(WORDS)) == session_codec.encode(frozenset(reversed(WORDS)))
    mixed = {1, "1", (1, 2), 2.5, None, frozenset({"x"})}
    assert session_codec.encode(mixed) == session_codec.encode(set(reversed(list(mixed))))


def test_decoding_and_encoding_again_reproduces_the_bytes_and_tuples_keep_their_order():
    value = {"tags": set(WORDS), "frozen": frozenset(WORDS[:7]), "pair": ("b", "a"), "nested": [{"s": {"y", "x"}}]}
    first = session_codec.encode(value)
    again = session_codec.encode(session_codec.decode(first))
    assert again == first and session_codec.decode(first)["pair"] == ("b", "a")


@pytest.mark.parametrize("seed", ["24", "46", "64"])
def test_a_legacy_session_with_sets_migrates_under_hash_seeds_that_used_to_refuse_it(seed):
    test = ROOT / "backend" / "tests" / "test_prereqai_session_safe_unpickle.py"
    done = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", str(test), "-k", "every_pickle_protocol"], capture_output=True, text=True, cwd=ROOT,
                          env={**os.environ, "PYTHONHASHSEED": seed}, timeout=300)
    assert done.returncode == 0, done.stdout[-1500:]
