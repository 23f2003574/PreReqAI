"""The local blind review app: loopback only, blind, token-guarded, and recording through the same import as the file workflow."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from backend.prereqai_eval import review, review_app

pytestmark = pytest.mark.prereqai
SET = "prerequisites"


@pytest.fixture()
def app(tmp_path):
    server, token = review_app.make_server(SET, folder=tmp_path)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", token, tmp_path
    server.shutdown()
    server.server_close()


def _call(url, data=None, headers=None):
    request = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None, headers=headers or {}, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read().decode(), dict(response.headers)
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(), dict(error.headers)


def test_the_sheet_and_page_never_carry_the_ai_label(app):
    url, _, _ = app
    status, body, headers = _call(url + "/sheet")
    sheet = json.loads(body)
    first = review.items(SET)[0]
    assert status == 200 and sheet["blind"] is True and all("ai_label" not in row for row in sheet["items"])
    assert str(first["ai_label"]) not in json.dumps(sheet["items"][0]) or str(first["ai_label"]) in json.dumps(first["choices"])
    page = _call(url + "/")
    assert page[0] == 200 and "ai_label" not in page[1] and headers["Cache-Control"] == "no-store"


def test_a_decision_is_recorded_as_a_human_review_once_the_token_is_given(app):
    url, token, folder = app
    item = review.items(SET)[0]
    body = {"reviewer": "Ada", "key": review.issue_key("Ada", folder), "decisions": {item["id"]: item["choices"][0]}}
    assert _call(url + "/submit", body)[0] == 403  # no token
    assert _call(url + "/submit", body, {"X-Review-Token": "wrong"})[0] == 403
    status, text, _ = _call(url + "/submit", body, {"X-Review-Token": token})
    assert status == 200 and json.loads(text)["recorded"] == 1
    entry = review.load_store(SET, folder)["items"][item["id"]]
    assert entry["reviews"][0]["reviewer"] == "Ada" and entry["reviews"][0]["kind"] == "human" and entry["reviews"][0]["blind"] is True and entry["reviews"][0]["label"] == item["choices"][0]


def test_bad_submissions_are_refused_and_record_nothing(app):
    url, token, folder = app
    item = review.items(SET)[0]
    headers = {"X-Review-Token": token}
    for body in ({"reviewer": "", "decisions": {item["id"]: item["choices"][0]}}, {"reviewer": "Ada", "decisions": {item["id"]: "not a choice"}}, {"reviewer": "Ada", "decisions": []}):
        assert _call(url + "/submit", body, headers)[0] == 400
    assert not (folder / f"{SET}.json").exists()
    assert _call(url + "/submit", {"reviewer": "A", "decisions": {}}, {"X-Review-Token": token, "Host": "evil.example"})[0] == 403


def test_it_listens_on_the_loopback_address_only_and_refuses_other_hosts(app):
    url, token, _ = app
    assert url.startswith("http://127.0.0.1:")
    assert _call(url + "/sheet", headers={"Host": "evil.example"})[0] == 403
    assert _call(url + "/nothing")[0] == 404
    server, _ = review_app.make_server(SET)
    assert server.server_address[0] == "127.0.0.1"
    server.server_close()


def test_an_unknown_label_set_is_refused_by_the_command(capsys):
    with pytest.raises(SystemExit):
        review_app.main(["nonsense"])


def test_the_evidence_passages_reach_the_page_data_and_misconceptions_are_reviewable(tmp_path):
    first = review.export_sheet("prerequisites")["items"][0]["context"]
    assert first["passages"] and all({"page", "sentence"} <= set(p) for p in first["passages"])
    sheet = review.export_sheet("misconceptions")
    assert sheet["items"] and {"misconception", "remediation", "provenance"} <= set(sheet["items"][0]["context"]) and "ai_label" not in json.dumps(sheet)
    negatives = [i for i in review.items("prerequisites") if i["ai_label"] == "not_needed"]
    assert negatives and all("negative control" in i["context"]["sampled_as"] for i in negatives)
