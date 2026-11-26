## 1. Storage

- [x] 1.1 Add the `Origin` enum and a `conversations.origin` column with migration 0013. Verify: a single migration head, and the migration on Postgres gives existing rows `chat`.
- [x] 1.2 Backfill routine, dream and review conversations in the migration. Verify: on Postgres, rows inserted at revision 0012 read back with the right origin after upgrading, and near-miss titles stay `chat`.

## 2. Creators

- [x] 2.1 Give `Store.create_conversation` an `origin` argument and pass it from the dream handler, the review webhook and the routine handler. Verify: a test per creator, and the web UI creates `chat`.

## 3. API

- [x] 3.1 Return `origin` on list, get and create. Verify: tests that every existing field is still returned.
- [x] 3.2 Add the `origin`, `q` and `limit` filters to the list. Verify: tests for repeated origins, a 422 on a bad origin or an over-limit `limit`, case-insensitive `q`, and `%` and `_` in `q` matching literally on Postgres.

## 4. Checks

- [x] 4.1 Ruff and the tests pass, and `openspec validate --all --strict` passes.
