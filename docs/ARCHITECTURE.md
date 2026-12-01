# Architecture

How the suite is built, and why. For running it see [RUNNING.md](RUNNING.md); for adding cases see [WRITING-TESTS.md](WRITING-TESTS.md).

## Layers

```mermaid
flowchart TB
    subgraph tests["tests/: one Tavern YAML file per endpoint, one document per case"]
        Y["test_pl_01_create.tavern.yaml<br/>test_name: T-PL-01-H1 …<br/>usefixtures · stages · verify_response_with"]
        PY["cross/test_x_data_driven.py<br/>X-01, X-02, X-08, X-09 (plain pytest)"]
        FW["framework/test_framework.py<br/>self-tests, no API"]
    end
    subgraph pkg["src/runlist_tests: the framework"]
        PL["plugin.py<br/>settings + guard · fixtures · tags from case IDs<br/>known issues · Tavern hooks"]
        DATA["data.py<br/>RunData · Fresh · TestUser · PlaylistRef · Catalog · Cleanup"]
        API["api.py<br/>Api.as_(user).playlists.create(…)"]
        HTTP["http.py<br/>ApiClient (requests.Session)"]
        INV["invariants.py<br/>the rules every response follows"]
        VER["verify.py<br/>checks YAML can't express"]
        SCH["schemas.py + schemas/*.json<br/>JSON Schema 2020-12, offline registry"]
        CFG["config.py<br/>Settings · assert_dev"]
        INVT["inventory.py<br/>§8 endpoints · paged lists"]
    end
    TAV["Tavern (pytest plugin)"]

    Y --> TAV
    TAV -- "after_every_response hook" --> INV
    Y -- "verify_response_with" --> VER
    Y -- "{owner.token} {pl_fresh.etag}" --> DATA
    PY --> API & VER & INVT
    PL --> DATA & CFG
    DATA --> API --> HTTP --> INV
    VER --> SCH
    INV --> SCH
    HTTP & TAV --> DEV[("dev stack<br/>localhost:8081")]
```

| Module | Responsibility |
|---|---|
| `config.py` | `Settings` (environment > `.env` > defaults) and `assert_dev`: the guarantee that the suite only reaches the local dev stack. The admin password is kept out of `repr`. |
| `http.py` | `ApiClient`: one `requests.Session` for the Python side, base URL, timeouts, the contract check on every response. `expect()` for setup steps. |
| `api.py` | The endpoints the fixtures need, grouped by area and bound to a caller: `Api(client).as_(user).follows.favorite(id)`. They raise on unexpected answers: they're for setup and cleanup, never for the cases under test. |
| `data.py` | The test data model: `TestUser` (auto re-login), `PlaylistRef` (live `etag`), `Catalog` (resolved by slug), `RunData` (run-scoped, read-only), `Fresh` (test-scoped, deleted after the test), `Cleanup`, `Account`, `Text`. |
| `invariants.py` | The §6 / X-12 rules, checked on every response from both paths. |
| `schemas.py` | Loads `schemas/*.json` into a `referencing.Registry` keyed by `$id`; compiled validators are cached. |
| `verify.py` | The functions YAML calls through `verify_response_with`: schema, field errors, ordering, contiguity, ETag change, JWT claims, paging… |
| `inventory.py` | API-Test-Design.md §8 as data (74 endpoints, their auth) and the 15 paged lists, for the data-driven cases. |
| `plugin.py` | The pytest plugin (`-p runlist_tests.plugin` in `pyproject.toml`): see below. |

## Why Tavern, and where plain pytest

The cases are **Tavern YAML**: one file per endpoint (`T-<AREA>-<NN>`), one YAML document per case, `test_name` starting with the case ID. A case reads like its row in the design: the request, the expected status, the body fields that matter, and named checks for the rest. Tavern runs on pytest, so markers, fixtures, xdist, JUnit XML and Allure all work unchanged.

Four cases are **plain pytest** (`tests/cross/test_x_data_driven.py`): X-01, X-02 and X-08 run over the endpoint inventory with paths that need run data (`/playlists/{pl_public}/tracks`), and Tavern formats a parametrized value only once; X-09 has to wait for a token to expire. They use the same client, contract checks and verify functions, and `@pytest.mark.case("X-08")` ties them to the design.

## Object design

**Fixture objects format as the design's placeholders.** The YAML uses the design's own vocabulary because the objects behind it implement `__str__` and properties:

| YAML | Object | Value |
|---|---|---|
| `{owner}`, `{fresh}` | `TestUser.__str__` | the username |
| `{owner.token}` | `TestUser.token` | a valid access token; logs in again after 12 minutes (tokens live 15, §3 rule 8) |
| `{fresh.refresh}`, `{fresh.email}`, `{fresh.user_id}` | properties | the current session's refresh token, `<username>@example.com`, the ID |
| `{pl_public}`, `{pl_fresh}` | `PlaylistRef.__str__` | the playlist ID |
| `{pl_fresh.etag}` | `PlaylistRef.etag` | the **current** ETag, read as the owner when the stage is formatted: versions stay opaque (§3 rule 6) |
| `{pl_fresh.weak_etag}`, `{stale}` | | `W/"<version>"` (P3), `"999999"` (P1) |
| `{catalog.t1}`, `{catalog.t123}`, `{catalog.t_many}` | `Catalog` | track IDs resolved by slug at the start of the run (§4.4) |
| `{text.x121}`, `{text.e37}`, `{text.ids101}` | `Text.__getattr__` | 121 × `x`, 37 × `é` (74 bytes), `1,2,…,101` |
| `{run}`, `{pw}`, `{missing}`, `{missing_id}`, `{bad_token}`, `{base_url}`, `{origin}` | autouse fixtures | available in every file without `usefixtures` |

Lists go into JSON with `!force_original_structure "{catalog.t123}"`, single IDs with `!int "{catalog.t1}"`.

**Clients describe the API; tests decide what's right.** `api.py` exists for fixtures: each method is one endpoint and expects success. Cases never call it: they send their own requests through Tavern, so the same endpoint can be called with a bad token, a malformed body or a stale ETag.

**Checks are named, not inlined.** YAML matches the values a case names (`json:` with strict matching off: unnamed fields are ignored). Everything else is a named function in `verify.py` (`track_order`, `invalid_fields`, `item_has`, `sorted_by`…), each with a message that names what was expected and what came back.

## The plugin

`plugin.py` turns YAML files into the suite:

1. **Dev only.** `pytest_configure` loads the settings; `assert_dev` refuses any `BASE_URL` host except `localhost`, `127.0.0.1`, `::1` and `host.docker.internal` (for `act`). The run stops with a usage error before any test.
2. **Tags from the case ID.** `T-PL-01-H1` gets `happy` + `p1`; `…-L1` gets `limit` + `p3`; any other letter its category + `p2`; the folder gives the area (`playlists`). YAML only lists what the ID can't tell: `p3` for the cases the design marks (P3), `serial`, `admin`, `known_issue(...)`. The hook runs `tryfirst`, so `-m p1` sees the derived tags.
3. **Allure labels.** Epic = area, feature = `T-PL-01 POST /playlists` (from the inventory), story = category, severity = priority (p1 critical, p2 normal, p3 minor), issue link = the finding.
4. **Known issues.** `known_issue("F-03")` → `xfail(strict=True)` with the finding as reason, plus a `known-issue` tag and a link to [FINDINGS.md](FINDINGS.md). `--known-issues=fail` skips the conversion.
5. **Admin tests are opt-in.** Without `--admin`, tests marked `admin` are deselected (they need the admin password and leave catalog rows).
6. **Tavern hooks.** `after_every_response` runs `invariants.check` on every response of every YAML test. `before_every_request` sets a timeout. `before_every_test_run` drops secret-looking variables (`PASSWORD`, `SECRET`, `TOKEN`, `KEY`) from Tavern's `tavern.env_vars`, because Tavern prints all variables when a format key is missing.

## The request path

1. Tavern formats the stage with the variables (fixtures, saved values) and sends it with `requests`.
2. The plugin's `after_every_response` hook runs the contract checks of `invariants.py`:
   - a body is `application/json`; a `204` has none;
   - every `4xx`/`5xx` is the error envelope (`schemas/error.json`; `406` excepted: the client refused JSON);
   - no `password`, `password_hash` or `auth_subject` anywhere in a body;
   - `*_at` fields are ISO 8601 UTC (GEN-05), `duration` is `[h:]m:ss` (GEN-07), an `ETag` is `"<integer>"`.

   A violation fails the test that made the request. These rules run on every one of the ~2,000 responses of a run, not in a handful of dedicated tests.
3. Tavern matches `status_code`, `headers` and `json`, then calls each `verify_response_with` function, then `save`s values for the next stages.

Fixtures send through `ApiClient`, which runs the same checks.

## Test data

```mermaid
sequenceDiagram
    participant P as pytest (per xdist worker)
    participant R as RunData (session)
    participant F as Fresh (per test)
    participant A as API (dev)
    P->>R: first test that needs run data
    R->>A: GET /reference/playlist-roles (API is up?)
    R->>A: sign up + log in t{run}.owner, editor, viewer, stranger
    R->>A: resolve the catalog by slug (Abbey Road, t1…t5, Rock, George Harrison…)
    R->>A: pl_private, pl_public (owner's favorite), pl_shared (editor, viewer)
    R->>A: editor, then stranger, follow owner
    loop every test
        P->>F: fixtures: fresh, pl_fresh, full, account…
        F->>A: create what the test changes
        Note over F,A: the test runs (Tavern stages)
        F->>A: delete it, newest first (also when the test failed)
    end
    P->>R: session end
    R->>A: DELETE /me for every user the run created (cascade)
```

- **Run data** (`owner`, `editor`, `viewer`, `stranger`, `pl_private`, `pl_public`, `pl_shared`, `catalog`) is session-scoped and read-only. Each xdist worker has its own run ID and therefore its own users and playlists: workers never share writable data.
- **Fresh data** (`fresh`, `fresh2`, `pl_fresh`, `pl_fresh5`, `pl_dup`, `pl_full`, `pl_18`, `pl_empty`, `pl_own`, `full`, `fresh_cab`, `fresh_full`, `account`…) comes from `Fresh`, a factory with a `Cleanup` stack: everything is undone after the test, newest first, best effort (a cleanup failure is logged, never raised).
- **Cleanup has four layers.** `Fresh` after each test; `sweep` after tests that create through the endpoint under test (create, copy: it deletes whatever the fixture users own beyond the run's three playlists, including a playlist the API should have refused); `RunData.close()` deletes every user the run signed up (`DELETE /me` cascades to playlists, library, follows) and every account a sign-up test may have created; `make sweep` deletes `t<6 hex>.*` users left by a killed run. The only data that outlives a run on purpose is the catalog rows of the opt-in `admin` tests, which the API can't delete (`make stack-reset`).
- **The catalog** is resolved by slug at the start of the run (§4.4): seed IDs change, slugs don't.

## Parallelism

pytest-xdist runs 4 workers by default (`WORKERS=N`). Each worker is a separate process with its own run data, so tests within a worker run in sequence and the shared fixture users never hit their 20-playlist or 5-favorite limits.

The one thing all workers share is the catalog: an artist's `follower_count`. Every test that follows or unfollows an artist takes `artist_lock`, a cross-process `filelock` in pytest's shared temp directory, listed first in `usefixtures` so it's released after the test's users are deleted. The before/after case (T-FOL-03-H2) is also tagged `serial`.

As in the Java suite, the API is the ceiling: sign-up and login hash passwords with bcrypt. 4 workers run the whole suite in about 40 seconds.

## JSON Schemas

`src/runlist_tests/schemas/` has one draft 2020-12 schema per response shape, plus `common.json` with the shared definitions (`playlist-summary`, `track-card`, `user-ref`, `page`, `timestamp`…). They're the same files as the Java suite's, proven against the same API. Each `$id` is `https://runlist.test/schemas/<file>`; `schemas.py` registers them in a `referencing.Registry`, so relative `$ref`s resolve offline, and checks on load that every `$id` matches its file name.

The schemas also encode the §6 "never" rules (a public profile has no `email`, a playlist summary no `share_token`). They require what the design guarantees and allow extra fields, so the API can add fields without breaking the suite.

## Reporting

- **Allure 3**: `allure-pytest` writes `reports/allure-results`; Tavern attaches each stage's request and response. `npx allure@3 generate` builds a single-file report (`allurerc.mjs`: grouping epic → feature → story, a *Known API differences* category, noise labels hidden, history in `reports/history.jsonl`).
- **JUnit XML** (`reports/junit.xml`): the input of `scripts/results-summary.py`, the Markdown summary and quality gate (also the GitHub job summary).
- **Traceability**: `scripts/coverage.py` maps every case ID of API-Test-Design.md to its test and writes [COVERAGE.md](COVERAGE.md).

## Technology choices

| Need | Choice | Why |
|---|---|---|
| Runner | pytest 9 | Markers, fixtures with scopes, plugins, parametrization; the base of Tavern |
| API tests | Tavern 3.7 | Declarative YAML cases that read like the design's tables; stages, `save`, hooks, Allure integration |
| HTTP (fixtures) | requests | What Tavern uses; one library, one behavior |
| JSON Schema | jsonschema 4 + referencing | Draft 2020-12, offline `$ref` registry, every error reported |
| Paths in checks | JMESPath | Already a Tavern dependency; `items[].track.track_id` |
| Parallelism | pytest-xdist + filelock | Process isolation (own run data per worker) and a cross-process lock for the one shared counter |
| Environment | uv | One tool for Python, the virtualenv and a lockfile (`uv.lock`); fast in CI with its cache |
| Lint | ruff, yamllint, actionlint | Python, the YAML tests and the workflow |
| Report | Allure 3 (`npx allure@3`) | Steps with request/response, categories, history; no Java needed |
| CI | GitHub Actions + act | Manual workflow with an ephemeral dev stack; the same file runs locally with act |
