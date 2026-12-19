# Learner profile format (version 3)

A learner profile is one JSON file, `<name>.json`, in `PREREQAI_PROFILE_DIR` (or any path given to the CLI). It is also the document the profile export
(`GET /api/profiles/{name}/export`, `prerequisites profile FILE --json`) writes and the import (`POST /api/profiles/{name}/import`) reads.

```json
{
  "format": "prereqai-learner-profile",
  "schema_version": 3,
  "known": ["Linear Algebra"],
  "studied": ["Probability"],
  "quiz": {
    "Softmax:1": {"concept": "Softmax", "attempts": 3, "knew": 2, "missed": 1, "streak": 1, "last_outcome": "knew",
                  "first_seen": "2026-11-20T10:00:00Z", "last_seen": "2026-11-22T10:00:00Z", "interval_hours": 72.0, "due": "2026-11-25T10:00:00Z"}
  }
}
```

* `known` and `studied` are concept names in PreReqAI's spelling; a concept is one or the other (known wins). Names PreReqAI does not know are never added by a request.
* `quiz` is the answer history per question (`<concept>:<number>`), with the next review time (see `backend/spaced_review.py`). Version 1 files have no `quiz` and are read as an empty history; version 1 and 2 files are read without loss and become version 3 the next time they are saved, and the file they replace is first kept once as `<name>.json.v1.bak` or `<name>.json.v2.bak` (an existing backup is never overwritten).
* An entry that has had answers the system graded itself also carries `graded_attempts`, `graded_correct`, `graded_streak`, `high_confidence_right`, `high_confidence_wrong` and `graded_history`: the last 20 graded answers in order (the growth policy: older answers survive only as the counters, so a profile holds at most 5000 questions x 20 short codes). Each code is correct `1` or `0`, the confidence `l`, `m` or `h`, and from version 3 `@` and the UTC time the answer was given: `1h@2026-11-23T13:03:48Z`. A bare `1h` comes from a version 2 profile and has no known time (it is never given one).
* A file is rejected, and never overwritten, when it is not valid JSON, has another `format`, a newer `schema_version`, a malformed entry, more than 2000 names or 5000 questions, or is larger than 1 MiB.

* An entry may carry `answer_formats`, `{format: assessed answers given in it}` (format is `choice`, `text` or `self_graded`). It is optional and needs no version bump; an entry saved before it existed has none, and an export then says `unknown` instead of assuming `choice`.
* A profile may carry `reveals`, `{question_id: UTC time}`: when the learner was last shown the answer to a question (a reveal in any session or review), at most 200, the oldest dropped first. It lives beside `quiz`, not in it, because a question can be revealed before it is ever answered. An answer to that question within `review_servings.REVEAL_HOURS` (24 h) of the reveal is checked but not recorded as evidence. Both exports (`GET /api/profiles/{name}/export` and `GET /api/me/export`) include it when present; an import restores it (malformed entries are dropped, as when the file is read) and keeps any reveal the profile it replaces already holds, so a round trip never reopens the window. A document without it, from before 17 Dec 2026, imports as before. Erasing the profile removes it with the file. Optional; no version bump.
* An entry may carry `imported_at`, the UTC time its assessed answers arrived through `POST /api/profiles/{name}/import`. Imported answers still count for the learner's plans and mastery, but a research export with provenance `real` (the attempt-log endpoint and `--export-log`) leaves the whole question out and counts it in `export.excluded_imported_questions`, because nothing shows those answers were collected under this installation's consent. The tag survives later answers, a re-export and a re-import (the first import time is kept). It is optional and needs no version bump.

## Exporting attempts for the predictive evaluation

`python -m backend.prereqai_eval --export-log --profile FILE [--profile FILE ...] [--out LOG.json] [--salt SALT] [--provenance real --provenance-evidence "how the answers were collected"]` writes a `prereqai-attempt-log` (version 1) file that `python -m backend.prereqai_eval --predictive --log LOG.json` reads as it is. A running server with API tokens offers the same through `POST /api/profiles/{name}/attempt-log` (body: optional `salt`, `provenance`, `provenance_evidence`); it needs authentication to be on and reaches only the caller's own profiles.

* Learner names become keyed pseudonyms (HMAC-SHA256 under a salt, 16 hex digits). Without `--salt` a fresh random salt is drawn for every export, so two exports share no pseudonym and nothing can be joined across them; with a salt you keep, exports are reproducible. The salt is never written to the file; the `export` block records only how the pseudonyms were made.
* This is pseudonymisation, not anonymisation. Whoever holds the salt and a candidate name can recompute the pseudonym, and the concepts, questions and times together may identify a person. Treat the file as personal data, keep a chosen salt apart from it and do not publish it.
* `provenance` stays `unknown` unless you say otherwise; `real` is refused without evidence, and the evaluation reports a log as real only with evidence and enough learners and answers (see the module docstring of `backend/prereqai_eval/predictive.py`).

## Managing a profile

| | API (needs `PREREQAI_PROFILE_DIR`) | CLI | Page |
|---|---|---|---|
| list | `GET /api/profiles` | | |
| show | `GET /api/profiles/{name}` | `prerequisites profile FILE` | Learner profile section |
| mark known / studied | `PATCH /api/profiles/{name}` `{"add_known": [...], "add_studied": [...]}` | `--known`, `--studied` | Mark known / Mark studied |
| forget concepts | `PATCH` `{"forget": [...]}` | `--forget` | Forget |
| delete quiz history | `PATCH` `{"forget_quiz": [...]}` | `--forget-quiz` | |
| export | `GET /api/profiles/{name}/export` | `--json` | Export link |
| import | `POST /api/profiles/{name}/import` (`?replace=true` to overwrite) | | |
| delete | `DELETE /api/profiles/{name}?confirm=true` | | |

Changes are written atomically (a temporary file, read back and checked, then moved into place), so an interrupted or faulty write keeps the previous profile. Quiz mastery
is never touched except by `forget_quiz` or `replace`. A forgotten concept no longer shapes later plans, because plans read only `known` and `studied`.

## What an import refuses

`POST /api/profiles/{name}/import` holds the document's quiz history to what this installation could have recorded and answers 422, naming the entry, for: a concept question (`Softmax:1`) that does not exist or belongs to another concept than the one stated, a question id of a kind PreReqAI does not store (anything but a concept question or `paper~`, `claim~`, `equation~`, `order~`), a `first_seen`, `last_seen`, `graded_first_at`, `imported_at` or graded-history time more than ten minutes in the future, a `due` before `first_seen`, a `streak` that does not follow from the answers (a `knew` outcome with streak 0 is the held state of an early success after a miss and needs `early_answers`), an `interval_hours` outside 0 to 365 days, a `paper~` or `claim~` question filed under a concept that is neither a registry concept, a prerequisite subject nor a confirmed custom concept (or whose stored `paper_item` is of the wrong kind, or is a cloze item whose answer does not name that concept), and an `order~` question filed under anything but `Reading practice`. `equation~` items are accepted as before and never count as mastery evidence. Nothing is stored when any entry is refused. Loading a profile file from disk stays tolerant of older files.
