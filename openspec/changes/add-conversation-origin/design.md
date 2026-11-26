## Context

Conversations are made in four places: the web UI (`POST /api/conversations`), the dream handler, the GitHub webhook (one per review, or per too-large or round-cap notice) and the routine handler. Only routine runs carry a marker today (`routine_id`). The rest can be told apart only by title.

## Decisions

**A stored column, not a derived one.** `origin` is a `Text` column, not null, with a server default of `chat`, holding an `Origin` value. Deriving it from `routine_id` and titles would keep the guessing in every client, and `routine_id` is cleared when a routine is deleted, which would turn those runs back into chats.

**The creator sets it.** `Store.create_conversation` takes `origin`, default `chat`. The dream handler passes `dream`, the webhook passes `review`, the routine handler passes `routine` with `routine_id`. The web UI passes nothing.

**Backfill is best-effort and anchored.** The migration labels existing rows in this order, touching only rows still `chat`:

1. `routine_id IS NOT NULL` becomes `routine`.
2. A title that is exactly `Dream <date> <hh:mm>` becomes `dream`, the form the dream handler writes.
3. A title that is exactly `review <owner/repo>#<n> @ <7 hex>`, `too large <owner/repo>#<n>` or `round cap <owner/repo>#<n>` becomes `review`, the three forms the webhook writes.

Review conversations have no column that marks them, so their titles are the only signal. The webhook is the only writer of those forms and a chat is titled from its first line only while it is `New conversation`, so a title only matches by someone typing the exact form. That risk is accepted. Routine runs whose routine was deleted before this migration lost their `routine_id` and stay `chat`; there is no data to find them by.

**Filters narrow the existing query.** `origin` repeats and is validated against the enum, so a bad value is a 422. `q` is a case-insensitive title substring with `%` and `_` escaped, the same way the sources `contains` filter does. `limit` defaults to 50 and is capped at 200 by validation, not by silently clamping.

## Alternatives considered

- **Infer origin in the client.** Cheap, but it is the guessing this change removes.
- **A Postgres enum type.** Adding a value later needs a migration step that a text column with an application enum avoids, which is how `mode` is stored.
- **An index on `origin`.** The list is ordered by `updated_at` and capped, and there are few rows. Add one if the list gets slow.
