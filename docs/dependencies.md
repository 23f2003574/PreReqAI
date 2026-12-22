# Dependencies

`requirements.txt` (runtime), `requirements-dev.txt` (tests) and `requirements-browser.txt` (browser tests) hold the version ranges PreReqAI supports. Each has a hash-pinned lockfile next to it
(`requirements.lock`, `requirements-dev.lock`, `requirements-browser.lock`): every package, transitive ones included, pinned with `==` and its sha256 hashes, valid for Python 3.10 and newer on every platform (the
environment markers choose the right pin). Production and CI install from the lockfiles:

```bash
pip install --require-hashes -r requirements.lock
```

`--require-hashes` refuses any file whose hash is not listed, so a build gets the same bytes every time.

## Regenerating a lockfile

Do this when a requirements file changes or a dependency must move (a Dependabot pull request, a security advisory):

```bash
pip install uv
uv pip compile requirements.txt --universal --python-version 3.10 --generate-hashes --no-header -o requirements.lock
uv pip compile requirements-dev.txt --universal --python-version 3.10 --generate-hashes --no-header -o requirements-dev.lock
uv pip compile requirements-browser.txt --universal --python-version 3.10 --generate-hashes --no-header -o requirements-browser.lock
python -m backend.dependency_lock check
```

Add `--upgrade-package NAME` to move one package only. Commit the lockfiles with the change that needs them; CI fails when a lockfile is not pinned, lacks a hash or misses a package a requirements file names.

## Audit

CI runs `pip-audit` on `requirements.lock` for every push and every week, and `python -m backend.dependency_lock audit audit.json` fails the job when the report lists a vulnerable pin. The runtime lock is what a
deployment installs, so it is the one audited; the test-only packages are not shipped.

An advisory that has no fixed version yet can only be accepted by name, with the reason it does not reach PreReqAI, in `ACCEPTED_WITHOUT_FIX` (`backend/dependency_lock.py`). The job prints it as a warning and fails again as
soon as a fixed version is published: move the pin and delete the entry then.
