# test-restapi-python

Automated tests of the **Runlist REST API** ([restapi-spring-runlist](https://github.com/oggmont/restapi-spring-runlist)) in Python, built from the test design in [design-system-runlist/API-Test-Design.md](https://github.com/oggmont/design-system-runlist/blob/main/API-Test-Design.md).

- **All 74 endpoints and the cross-cutting rules**: 536 design cases, 533 automated, 3 skipped on purpose (unreachable with today's seed, each visible in the report). About 770 test runs with the data-driven ones, **~40 seconds** on 4 workers.
- **Tavern YAML** for the cases: one file per endpoint, one document per case, named by its design ID (`T-PL-01-H1`). They read like the design's tables.
- **Every response is validated**: JSON Schema (draft 2020-12) for each shape, plus the contract rules on every single response (error envelope, JSON content type, no secret fields, timestamp, duration and ETag formats).
- **Dev only.** The suite refuses to start unless the API is on this machine. It never touches prod.
- **Leaves nothing behind.** Each test deletes what it created; each run deletes every user it signed up.
- **Known API differences are tracked, not hidden**: they run as strict xfails linked to [docs/FINDINGS.md](docs/FINDINGS.md), and turn red the day they're fixed.
- **Allure 3 report**, a **manual GitHub Actions pipeline** with its own throwaway stack, and the same pipeline **locally** (`make pipeline`, or the workflow file itself with `act`).

## Stack

Python 3.13 · [uv](https://docs.astral.sh/uv/) · pytest 9 · Tavern 3.7 · jsonschema + referencing · requests · pytest-xdist · filelock · allure-pytest + Allure 3 · ruff · yamllint · GitHub Actions · act

## Quick start

Needs uv, Docker, and the two sibling repos (`../db-postgresql-runlist`, `../restapi-spring-runlist`). Node.js only for the HTML report.

```bash
make install      # .venv from uv.lock (uv installs Python 3.13 if needed)
make env          # .env: BASE_URL + admin credentials copied from the API's .env
make stack-up     # dev stack in Docker (reused if it's already running)
make test         # all but the opt-in admin tests
make serve        # Allure report in the browser
```

`make help` lists every command. [docs/RUNNING.md](docs/RUNNING.md) covers selection, settings, CI and troubleshooting.

| Command | Runs |
|---|---|
| `make smoke` | p1: the happy path of every endpoint |
| `make regression` | p1 + p2 |
| `make test` | everything except `admin` |
| `make green` | everything except `admin` and the known API differences |
| `make full` | everything, `admin` included |
| `make area AREA=playlists` | one area |
| `make one CASE=T-PL-01-H1` | one case |
| `make pipeline` | the CI pipeline on this machine: self-tests, stack, tests, report, summary, quality gate |
| `make act` | the GitHub workflow itself, locally, with act |

## A test

```yaml
---
test_name: T-PL-03-P1 stale version, nothing changed
marks:
  - usefixtures: [pl_fresh, owner]
stages:
  - name: If-Match stale
    request:
      url: "{base_url}/playlists/{pl_fresh}"
      method: PATCH
      headers: {Authorization: "Bearer {owner.token}", If-Match: "{stale}"}
      json: {name: "Stale {run}"}
    response:
      status_code: 412
      json:
        error: {code: precondition_failed}
  - name: the name is unchanged
    request:
      url: "{base_url}/playlists/{pl_fresh}"
      method: GET
      headers: {Authorization: "Bearer {owner.token}"}
    response:
      status_code: 200
      json:
        name: "{pl_fresh.name}"
```

`pl_fresh` is created for this test and deleted after it; `{owner.token}` is always valid; the plugin tags the case `precondition`, `p2` and `playlists` from its ID and folder, and checks the contract rules on both responses. [docs/WRITING-TESTS.md](docs/WRITING-TESTS.md) has the rest.

## Pipeline

**GitHub Actions**, manual only: *Actions → API tests → Run workflow*, or `gh workflow run api-tests.yml -f markers=p1`. It checks out the database and the API at the refs you choose, starts them in Docker inside the runner with throwaway secrets, runs the tests against `localhost`, and publishes the Allure report as an artifact and a summary on the run page. Failures fail the run; the known API differences don't (unless `fail_on_known_issues`). Details: [RUNNING.md › The pipeline in GitHub Actions](docs/RUNNING.md#the-pipeline-in-github-actions).

**Locally**: `make pipeline` runs the same steps against your dev stack; `make act` runs the workflow file in a container. See [RUNNING.md › The pipeline on your machine](docs/RUNNING.md#the-pipeline-on-your-machine).

## What the tests found

The suite asserts the design, so where the API differs a test fails on purpose and is tracked as a known issue instead of being bent to the API. It found ten such differences, from a misnamed field to wrong-type paging parameters answering `422` instead of `400`, each written up in [docs/FINDINGS.md](docs/FINDINGS.md) with the request, the answer and the document it contradicts. Nine have since been fixed in the API or settled in the design; one is still open (F-04: anonymous calls to unknown routes get `401`).

## Layout

```
.
├── pyproject.toml, uv.lock     dependencies, pytest/Tavern settings, markers, ruff
├── Makefile                    every command; make help
├── allurerc.mjs                Allure 3 report settings
├── .env.example                settings template (.env is git-ignored)
├── .github/workflows/api-tests.yml   the manual pipeline
├── scripts/
│   ├── dev-stack.sh            start/check/stop/reset the dev stack, sweep leftovers
│   ├── pipeline.sh             the pipeline's steps, locally
│   ├── results-summary.py      Markdown summary + quality gate (JUnit XML)
│   └── coverage.py             design case IDs → tests (docs/COVERAGE.md)
├── src/runlist_tests/          the framework
│   ├── plugin.py               pytest plugin: dev-only guard, fixtures, tags, known issues, hooks
│   ├── config.py               settings + dev-only guard
│   ├── http.py, api.py         HTTP client; endpoint clients for setup and cleanup
│   ├── data.py                 run data, fresh data, users, playlists, catalog, cleanup
│   ├── invariants.py           the rules every response follows
│   ├── verify.py               checks the YAML calls (verify_response_with)
│   ├── inventory.py            §8 endpoints and the paged lists, as data
│   ├── schemas.py, schemas/    JSON Schemas (draft 2020-12) and their registry
└── tests/
    ├── auth/ account/ users/ playlists/ tracks/ collaborators/
    ├── library/ follows/ catalog/ search/ reference/ admin/   Tavern YAML, one file per endpoint
    ├── cross/                  X-01 … X-12 (YAML + data-driven pytest)
    └── framework/              the framework's self-tests (no API)
```

## Documentation

| Document | For |
|---|---|
| [docs/RUNNING.md](docs/RUNNING.md) | Running locally and in CI, settings, reports, cleanup, troubleshooting |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the framework is built and why |
| [docs/WRITING-TESTS.md](docs/WRITING-TESTS.md) | Adding or changing a test case |
| [docs/FINDINGS.md](docs/FINDINGS.md) | Where the API differs from the design; answers to its open questions |
| [docs/COVERAGE.md](docs/COVERAGE.md) | Every design case and the test that covers it (generated) |

## Related repositories

| Repo | Role |
|---|---|
| [design-system-runlist](https://github.com/oggmont/design-system-runlist) | API-Design.md (contract), API-Test-Design.md (the cases these tests implement) |
| [restapi-spring-runlist](https://github.com/oggmont/restapi-spring-runlist) | The API under test |
| [db-postgresql-runlist](https://github.com/oggmont/db-postgresql-runlist) | Its PostgreSQL database and seed |
| [test-restapi-java](https://github.com/oggmont/test-restapi-java) | The same design in Java (JUnit, REST Assured) |
