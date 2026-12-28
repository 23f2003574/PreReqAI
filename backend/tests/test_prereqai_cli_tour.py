"""The terminal tour: offered in an interactive terminal until taken or skipped once, never to scripts, and always available as `prerequisites tour`."""
import io

import pytest

from backend import cli, cli_tour

pytestmark = pytest.mark.prereqai


class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.fixture
def terminal(tmp_path, monkeypatch):
    monkeypatch.setattr(cli_tour, "marker", lambda: tmp_path / "home" / "tour-seen")

    def answer(text):
        error = Terminal()
        monkeypatch.setattr("sys.stdin", Terminal(text))
        monkeypatch.setattr("sys.stdout", Terminal())
        monkeypatch.setattr("sys.stderr", error)
        return error
    return answer


def test_it_is_offered_until_it_is_skipped_once(terminal):
    for _ in range(2):
        shown = terminal("")  # closed without an answer: not a skip
        cli_tour.offer_tour()
        assert "type s to skip" in shown.getvalue() and not cli_tour.marker().exists()
    terminal("s\n")
    cli_tour.offer_tour()
    shown = terminal("")
    cli_tour.offer_tour()
    assert cli_tour.marker().exists() and shown.getvalue() == ""


def test_enter_walks_through_it_and_s_stops_it(terminal):
    shown = terminal("\n" * 20)
    cli_tour.offer_tour()
    assert all(title in shown.getvalue() for title, _ in cli_tour.STEPS) and cli_tour.marker().exists()
    shown = terminal("\ns\n")
    assert cli_tour.run_tour() == 0
    assert "2 of 6" in shown.getvalue() and "3 of 6" not in shown.getvalue()


def test_json_and_pipes_are_never_asked(terminal, monkeypatch):
    shown = terminal("s\n")
    cli_tour.offer_tour(as_json=True)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    cli_tour.offer_tour()
    assert shown.getvalue() == "" and not cli_tour.marker().exists()


def test_the_command_prints_every_step_when_piped(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli_tour, "marker", lambda: tmp_path / "home" / "tour-seen")
    assert cli.main(["prerequisites", "tour"]) == 0
    out = capsys.readouterr().out
    assert all(title in out for title, _ in cli_tour.STEPS)


def test_a_home_that_cannot_be_written_only_means_it_is_offered_again(tmp_path, monkeypatch, capsys):
    (tmp_path / "file").write_text("")
    monkeypatch.setattr(cli_tour, "marker", lambda: tmp_path / "file" / "tour-seen")
    assert cli_tour.run_tour() == 0
