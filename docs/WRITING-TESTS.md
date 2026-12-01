# Writing tests

How to add or change a case. Every test is a row of [API-Test-Design.md](https://github.com/oggmont/design-system-runlist/blob/main/API-Test-Design.md) §9 or §10; see [ARCHITECTURE.md](ARCHITECTURE.md) for how the pieces fit.

## Where a case goes

- One YAML file per endpoint: `tests/<area>/test_<area-id>_<what>.tavern.yaml` (`tests/playlists/test_pl_03_update.tavern.yaml` is T-PL-03). Small read-only endpoints may share a file (`tests/catalog/test_cat_10_to_16_details.tavern.yaml`).
- One YAML document (`---`) per case. `test_name` **starts with the case ID**: `T-PL-03-P1 stale version, nothing changed`. IDs are stable: add new ones, never renumber.
- The folder gives the area marker; the ID gives category and priority. Don't repeat them in `marks`.
- Plain pytest (`tests/cross/test_x_data_driven.py`) only for data-driven cases whose paths need run data, or cases Tavern can't express (waiting for a token to expire). Tie them to the design with `@pytest.mark.case("X-08")`.

## A case

```yaml
---
test_name: T-PLT-03-H1 append
marks:
  - usefixtures: [pl_fresh, owner, catalog]   # what the case needs (see the fixture list)
stages:
  - name: the current ETag
    request:
      url: "{base_url}/playlists/{pl_fresh}"
      method: GET
      headers: {Authorization: "Bearer {owner.token}"}
    response:
      status_code: 200
      save:
        headers: {before: ETag}
  - name: append {catalog.t4}
    request:
      url: "{base_url}/playlists/{pl_fresh}/tracks"
      method: POST
      headers: {Authorization: "Bearer {owner.token}", If-Match: "{before}"}
      json: {track_ids: [!int "{catalog.t4}"]}
    response:
      status_code: 201
      json:                                    # only the fields the case names; the rest is ignored
        added:
          - {position: 4, track_id: !int "{catalog.t4}", added_by: "{owner}"}
      verify_response_with:                    # what YAML can't express
        - function: runlist_tests.verify:schema
          extra_kwargs: {name: tracks-added}
        - function: runlist_tests.verify:etag_changed
          extra_kwargs: {previous: "{before}"}
```

Order of assertions (§3 rule 5): status, then `error.code`, then shape. Don't assert `error.message`: it's for people. For field errors, `invalid_fields` checks `error.details[].field`.

## The design's negative cases

| Code | How to write it |
|---|---|
| U1 no token | No `Authorization` header → `401`, `error.code: unauthorized` |
| U2/U3 bad, tampered token | Data-driven in X-01/X-02; per endpoint only when the table lists it. `{bad_token}`, `{tampered_token}` (fixture) |
| I1 malformed JSON | `headers: {Content-Type: application/json}` + `data: '{{"name": '` (braces are doubled: Tavern formats `data`) |
| I3 field fails validation | `verify_response_with: runlist_tests.verify:invalid_fields` with `fields: [name]` |
| E1 no body | `headers: {Content-Type: application/json}`, no `json:` / `data:` → `400` |
| E2 `{}` | `json: {}` → `422`, `invalid_fields` with every required field |
| N1 unknown | `{missing_id}` or `{missing}` → `404 not_found` |
| N2 can't view | A private playlist, as anon or `stranger` → `404` (never `403`) |
| F1 lacks the role | `viewer` writing, `editor` changing details, `stranger` on `/admin` → `403 forbidden` |
| P1 / P2 / P3 | `If-Match: "{stale}"` → `412`; no `If-Match` → `428`; `If-Match: "{pl_fresh.weak_etag}"` → `412` |

A negative request must be **otherwise valid**, with exactly one thing wrong. If it's refused for another reason, the case passes for the wrong reason, or a known issue turns into a false XPASS (that happened with F-09; see [FINDINGS.md](FINDINGS.md)).

## Data: fixtures and placeholders

Available everywhere (autouse): `{base_url}`, `{origin}`, `{run}`, `{pw}`, `{missing}`, `{missing_id}`, `{stale}`, `{bad_token}`, `{text.x121}` / `{text.e37}` / `{text.ids101}`.

Name the others in `usefixtures`:

| Fixture | Scope | What |
|---|---|---|
| `owner`, `editor`, `viewer`, `stranger` | run | The §4.2 users. `{owner}` is the username, `{owner.token}` a valid token. **Read-only.** |
| `pl_private`, `pl_public`, `pl_shared` | run | The §4.3 playlists (`{pl_public}` is the ID; `.share_token`, `.etag`). **Read-only.** |
| `catalog` | run | `.t1`…`.t5`, `.t123`, `.t_many` (21), `.t_20`, `.album_id`, `.album_slug`, `.label_slug`, `.song_id`, `.person_id`, `.genre_id`, `.other_genre_id`, `.band`, `.band2`, `.solo` |
| `admin` | run | The super user; skips without credentials |
| `fresh`, `fresh2` | test | New users |
| `account`, `account2` | test | Credentials for a sign-up the test sends (`{account}`, `{account.email}`); deleted if created |
| `pl_fresh` | test | Owner's private playlist, editor as editor, viewer as viewer, `{t1}`–`{t3}` |
| `pl_fresh5`, `pl_dup`, `pl_full`, `pl_18`, `pl_empty` | test | The same with `{t1}`–`{t5}`; `{t1} {t2} {t1} {t3}`; 20 tracks; 18 tracks; no tracks (owner's, no collaborators) |
| `pl_fresh_public` | test | `pl_fresh` made public by the owner's favorite |
| `pl_own` | test | A private playlist of `fresh` |
| `editor_playlist` | test | A playlist the editor owns |
| `full` | test | A user at the 5-favorite limit: `{full.user.token}`, `{full.favorites[0].id}`, `{full.spare}` |
| `fresh_cab` | test | A user with favorites `c`, `A`, `b` favorited in that order |
| `fresh_full` | test | A user who owns 20 playlists |
| `admin_artist`, `admin_album`, `curator` | test | Catalog rows the admin tests write to; `fresh` promoted to curator |
| `tampered_token` | test | The owner's token with a broken signature |
| `sweep` | test | **List first** in tests that create through the endpoint under test (create, copy): deletes what the fixture users own beyond the run's three playlists |
| `artist_lock` | test | **List first** in tests that follow or unfollow artists (shared `follower_count`) |

Rules (§3):

1. **Each test creates what it changes.** Run fixtures are read-only; anything a test writes comes from a test-scoped fixture or is created in its stages by a `fresh` user (deleted with the user).
2. **No absolute counts on shared data.** Assert relations: the item is in the list, the list is in order, a counter moved by one (`verify:delta`) on the test's own data.
3. **Resolve IDs by stable keys**: `{catalog.t1}`, never `165`.
4. **Versions are opaque**: send `{pl_fresh.etag}` or a saved `ETag`; never compute one.
5. **Fixtures for preconditions, stages for the case.** If a precondition needs more than two or three requests, or is shared, make it a fixture in `plugin.py` (backed by `Fresh` in `data.py`).

## Verification functions (`runlist_tests.verify:*`)

| Function | Checks |
|---|---|
| `schema(name)` | Body matches `schemas/<name>.json` |
| `invalid_fields(fields, code=None)` | `error.details[].field` names each field (`track_ids` matches `track_ids[0]`) |
| `paged(limit=20, offset=0)` | `items`, the echoes, `total ≥ len(items)`, `len(items) ≤ limit` |
| `empty_page()` | `items == []` and `total == 0` where there's a total |
| `contains(path, value)`, `not_contains`, `contains_all(path, values)` | JMESPath values include / exclude |
| `equals(path, expected)` | The values in this exact order |
| `item_has(where, has, path="items")` | The element matching `where` has the values in `has` (`"null"` = null; dotted keys) |
| `every(path, key, value)`, `every_has(path, keys)` | Every element (an empty list fails) |
| `count(path, expected=None, at_most=None)`, `non_empty(path)`, `distinct(path)` | Sizes |
| `value(path, expected)`, `differs(path, other)`, `delta(path, before, by)`, `at_most(path, other)` | One value |
| `sorted_by(path, descending=False, text=True)`, `sorted_by_keys(keys)` | Order (text: accent- and case-insensitive; nulls last) |
| `track_order(expected)` | A playlist's entries, in order, at positions 1..n |
| `etag_changed(previous)` | The write changed the ETag |
| `location(template)`, `header_endswith`, `header_contains`, `no_header` | Headers (`/api/v1/playlists/<playlist_id>` takes the ID from the body) |
| `jwt_claims(username, ttl)`, `is_jwt()` | Token shape and claims |
| `paged_contains(path, value)` | Some page of the list holds the value (follows `offset`) |
| `tree_ids_distinct()`, `unknown_filter()` | `/genres` has no duplicates; Q-T-05's two allowed answers |

Add a function when a check repeats or doesn't fit YAML. Each takes the `requests.Response` first, raises `AssertionError` naming what was expected and what came back, and gets a self-test in `tests/framework/`.

## When the API differs from the design

Keep asserting the **design**. Then:

1. Make sure the request is right and the case fails for the reason you think (`--known-issues=fail` prints it).
2. Add `- known_issue("F-nn")` to the case's `marks` (Python: `@pytest.mark.known_issue("F-nn")`).
3. Describe it in [FINDINGS.md](FINDINGS.md): the request, the answer, which document says otherwise, a fix.
4. Don't change the design or the API from here: report it to design-system-runlist or restapi-spring-runlist.

When a known issue starts passing, the run fails with `XPASS(strict)`: remove the mark and its row.

## Before you push

```bash
make lint          # ruff, yamllint, actionlint
make framework     # self-tests
make one CASE=T-PL-03-P1
make test
make coverage      # 0 missing; commit docs/COVERAGE.md
```
