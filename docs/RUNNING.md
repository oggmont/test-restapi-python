# Running the tests

Every run targets **dev**: the Docker stack on your machine, or the one the GitHub workflow starts inside its runner. Never prod: the suite refuses to start unless `BASE_URL`'s host is `localhost`, `127.0.0.1`, `::1` or `host.docker.internal` (the last one only so `act` can reach your machine).

- [Prerequisites](#prerequisites)
- [First run](#first-run)
- [Choosing what runs](#choosing-what-runs)
- [Reports](#reports)
- [The pipeline in GitHub Actions](#the-pipeline-in-github-actions)
- [The pipeline on your machine](#the-pipeline-on-your-machine)
- [Settings](#settings)
- [Cleaning up](#cleaning-up)
- [Troubleshooting](#troubleshooting)

## Prerequisites

| Tool | For | Check / install |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | Python 3.13, the virtualenv, the locked dependencies | `uv --version`. Install: `curl -LsSf https://astral.sh/uv/install.sh \| sh`, `brew install uv`, or `pipx install uv` |
| Docker | the dev stack | `docker version` |
| The sibling repos | the dev stack | `../db-postgresql-runlist` and `../restapi-spring-runlist` (or set `DB_REPO` / `API_REPO`) |
| Node.js 18+ | the Allure HTML report only (`npx allure@3`) | `node --version` |
| `act` (optional) | running the GitHub workflow locally | `brew install act` |
| `actionlint` (optional) | checking the workflow file | `brew install actionlint`, or the release binary in `~/.local/bin` |

uv installs Python 3.13 itself if it's missing (`.python-version`). Nothing else is installed globally.

## First run

```bash
make install      # .venv from uv.lock
make env          # .env: BASE_URL + the admin credentials of ../restapi-spring-runlist/.env
make stack-up     # DB + API in Docker, or reuse them if the API already answers
make test         # everything but the opt-in admin tests, ~40 s with 4 workers
make serve        # build the Allure report and open it
```

`make test` passes while the API still has the differences in [FINDINGS.md](FINDINGS.md): they run as strict xfails. `make green` leaves them out entirely; `KNOWN_ISSUES=fail make test` makes them fail.

## Choosing what runs

Each test carries pytest markers (API-Test-Design.md §7). Most are derived from the case ID by the plugin: `T-PL-01-H1` is `happy`, `p1` and `playlists`.

| Marker | Meaning |
|---|---|
| `p1`, `p2`, `p3` | Priority: every H1 (smoke) · everything else · limits and the cases marked (P3) |
| `happy`, `unauth`, `invalid`, `empty`, `notfound`, `forbidden`, `precondition`, `conflict`, `limit` | Case category |
| `auth`, `account`, `users`, `playlists`, `tracks`, `collaborators`, `library`, `follows`, `catalog`, `search`, `reference`, `cross` | Area (the folder) |
| `admin` | Needs the admin password and leaves catalog rows. **Deselected unless `--admin`.** |
| `serial` | Compares a shared counter (takes a cross-process lock) |
| `known_issue` | The API differs from the design ([FINDINGS.md](FINDINGS.md)); strict xfail |
| `framework` | The suite's own self-tests; need no API |

| Make | pytest |
|---|---|
| `make smoke` | `uv run pytest -n 4 -m p1` |
| `make regression` | `uv run pytest -n 4 -m "(p1 or p2) and not framework"` |
| `make test` | `uv run pytest -n 4 -m "not framework"` (admin deselected) |
| `make green` | `uv run pytest -n 4 -m "not framework and not known_issue"` |
| `make full` | `uv run pytest -n 4 --admin -m "not framework"` |
| `make admin` | `uv run pytest -n 4 --admin -m admin` |
| `make area AREA=playlists` | `uv run pytest -n 4 -m playlists` |
| `make one CASE=T-PL-01-H1` | `uv run pytest -v -k T-PL-01-H1` |
| `make framework` | `uv run pytest -m framework` |
| | `uv run pytest tests/playlists/test_pl_03_update.tavern.yaml` (one file) |
| | `uv run pytest -m "playlists and happy"` (any marker expression) |
| | `WORKERS=2 make test` (fewer workers; `-n 0` for none) |

## Reports

- `make report` builds the Allure 3 report into `reports/allure-report/index.html` (a single file); `make serve` builds and opens it; `make open` reopens the last one. The first build downloads `allure@3` through `npx`.
- Group by epic (area) → feature (endpoint, e.g. `T-PL-01 POST /playlists`) → story (category). Each Tavern stage shows its request and response. The category *Known API differences* lists the strict xfails, each with a link to its finding.
- `make summary` prints the Markdown summary of the last run (`reports/junit.xml`) and applies the quality gate.
- `make coverage` regenerates [COVERAGE.md](COVERAGE.md): every design case and the test that covers it.

## The pipeline in GitHub Actions

`.github/workflows/api-tests.yml` runs only when triggered by hand:

- GitHub → **Actions** → **API tests** → **Run workflow**, or
- `gh workflow run api-tests.yml -f markers=p1`
- `gh workflow run api-tests.yml -f admin=true -f fail_on_known_issues=true -f api_ref=my-branch`

| Input | Default | Meaning |
|---|---|---|
| `markers` | *(all)* | pytest `-m` expression: `p1`, `p1 or p2`, `playlists and not limit` |
| `admin` | `false` | Also run the admin tests (the stack is thrown away afterwards anyway) |
| `fail_on_known_issues` | `false` | Known differences fail the run |
| `workers` | `4` | pytest-xdist workers |
| `api_ref`, `db_ref` | `main` | Branch, tag or SHA of restapi-spring-runlist and db-postgresql-runlist to test |

What it does:

1. Checks out this repo and the two stack repos at the chosen refs.
2. Writes throwaway `.env` files: random JWT secret, random admin password (masked), nothing from prod.
3. Builds the API image with a GitHub Actions layer cache, starts PostgreSQL (which loads the seed) and the API with `scripts/dev-stack.sh`.
4. Installs uv, Python 3.13 and the locked dependencies (cached on `uv.lock`), runs the framework self-tests.
5. Runs the API tests against `http://localhost:8081/api/v1` inside the runner.
6. Builds the Allure report and uploads it as the **allure-report** artifact (plus **test-results**: raw Allure results and JUnit XML), kept 14 days.
7. Writes the summary to the run page and applies the quality gate.
8. Stops the stack and deletes its volumes.

Download the report: `gh run download <run-id> -n allure-report`, then open `index.html`.

## The pipeline on your machine

Two ways, for two needs:

**`make pipeline`**: the workflow's steps as a script (`scripts/pipeline.sh`), on your machine and against your dev stack. Fast (about a minute); use it before pushing.

```bash
make pipeline
MARKERS=p1 make pipeline              # smoke only
ADMIN=1 make pipeline                 # admin tests too
KNOWN_ISSUES=fail make pipeline       # strict gate
WORKERS=2 make pipeline
```

**`make act`**: the workflow file itself, run by [act](https://nektosact.com) in a container. Use it to test changes to `api-tests.yml`. Under act the workflow skips the steps that would start a second stack (their container names would clash with yours), points the tests at your running stack through `host.docker.internal`, and keeps the container's virtualenv in `/tmp` so your `.venv` is untouched. `--env-file .env` passes your admin credentials.

```bash
make stack-up
make act                       # everything but admin
make act MARKERS=p1            # smoke
make act-list                  # what act would run
actionlint                     # check the workflow file
```

The first `act` run downloads its runner image (`catthehacker/ubuntu:act-latest`, about 2 GB; `.actrc` picks it). `--bind` mounts this folder into the container, so `reports/` lands in your working tree as after a normal run. The two artifact uploads are skipped under act: its artifact server doesn't support `actions/upload-artifact` v7.

## Settings

Read in this order: environment variable, `.env`, default.

| Name | Default | Meaning |
|---|---|---|
| `BASE_URL` | `http://localhost:8081/api/v1` | The API under test. Dev hosts only. |
| `APP_ADMIN_USERNAME` | – | The seed's super user (`oscargm`), for the admin tests |
| `APP_ADMIN_PASSWORD` | – | Its password, as in the API's `.env`. Without it, admin tests skip. |
| `APP_JWT_ACCESS_TOKEN_TTL` | – | Set it (e.g. `1m`) only when the API runs with the same short TTL; enables X-09 |
| `KNOWN_ISSUES` | `xfail` | `fail`: known differences fail (same as `--known-issues=fail`) |
| `WORKERS` | `4` | pytest-xdist workers for the Make targets and the pipeline |

To run X-09: set `APP_JWT_ACCESS_TOKEN_TTL=1m` in `../restapi-spring-runlist/.env` and here, restart the API (`make restart` there), then `make one CASE=x09`. It waits about a minute. Remove the setting afterwards.

## Cleaning up

- Each test deletes what it created, and each run (each xdist worker) deletes every user it signed up; `DELETE /me` cascades to their playlists, library and follows. A normal run leaves nothing behind.
- A run you killed can leave users named `t<6 hex>.<role>`: `make sweep` deletes them from the dev database.
- The `admin` tests create artists and albums (named `Test Artist <run>…`, `Test Album <run>…`, `Promoted <run>`…) that the API can't delete. `make stack-reset` reloads the seed, which removes them along with everything else in the dev database.
- `make clean` deletes `reports/` and caches.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `ERROR: Refusing to run: BASE_URL=…` | `BASE_URL` isn't a local host. That's on purpose; point it at the dev stack. |
| Every test errors with `The dev API at … doesn't answer` | The stack isn't up: `make stack-up`, then `make stack-status`. API logs: `docker logs music-api`. |
| Admin tests are deselected | Pass `--admin` (`make admin`, `make full`). |
| Admin tests skip | `APP_ADMIN_PASSWORD` isn't set: `make env` (or copy it from the API's `.env`). |
| Admin login fails with `401 invalid_credentials` | The API sets the super user's password only while it has none. After changing it in the API's `.env`, `make stack-reset`. |
| `XPASS(strict)` on a `known_issue` test | The API (or the design) changed and the case passes now. Check the case still sends what the design says, then remove the mark and the row in FINDINGS.md. |
| `MissingFormatError` / `Key(s) not found in format` | A `{name}` in a YAML file isn't a fixture in `usefixtures`, an autouse placeholder or a saved value. Literal braces in a raw `data:` body are written `{{`. |
| `npx: command not found` | Install Node.js for the HTML report; the tests and the JUnit summary don't need it. |
| `act`: tests can't reach `host.docker.internal:8081` | Start the stack first (`make stack-up`); Docker Desktop provides that host name. |
