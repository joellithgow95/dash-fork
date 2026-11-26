## Context

Sources live in the `sources` table, one row per `kind` and `target`, with `every_minutes`, `enabled` and `checked_at`. The HTTP API lists all of them in one response, which is fine for a panel. A tool result goes into the model's context, so it needs bounds the panel doesn't.

## Decisions

**Cursor paging, not page numbers.** This follows the Model Context Protocol's pagination model: an opaque cursor, a server-chosen page size, and no `next_cursor` at the end. Rows are ordered by `id`, so a cursor is the last id seen. A source added or removed between two calls can't shift a page, which an offset would do.

**The cursor is opaque to the model.** The tool description says to pass it back unchanged. A malformed or foreign cursor returns an error that says to start again without one, and never an empty page, so the model can't mistake a bad cursor for the end of the list.

**Two bounds on a page.** `limit` defaults to 25 and is at most 100, and the page is also cut at 20,000 characters, the same cap as `run_command` and `fetch_url`. A target can be 2,000 characters, so 100 of them would be 200,000. When the character cap ends a page early, `next_cursor` still continues from the last row returned.

**`total` counts the filter, not the page.** One `COUNT` lets the model say "3 of 41" and decide whether to filter or keep paging. It is computed without the cursor, so it stays the same across a walk.

**Compact rows.** `id`, `kind`, `target`, `every_minutes`, `enabled` and `checked_at`, the same fields as the HTTP API. Nothing else, so the result stays small.

**Writes ask first.** A source makes dash fetch a URL on a schedule, so `add_source` and `change_source` default to `ask` in the tool policy. The approval card shows the kind, target and interval. A rule saved by "Allow always" covers the exact call, as for other tools.

**No delete.** `change_source` can set `enabled` to false, which stops checks and keeps the row and its history. Deleting waits for a person in the Data panel.

**Refusals are results, not exceptions.** A bad cursor, an invalid source and an unknown `id` come back as text, `Refused: ...` or the bad-cursor message, as `fetch_url` does, so one mistake doesn't end the turn through the tool retry limit. A `limit` above 100 is rejected by the tool's schema, whose message names the maximum.

**One validation, two front ends.** The tools build the same `NewSource` and `SourceChange` models as the HTTP routes and share the `web` URL rule through `web_url_problem`. Field errors are worded from the model's errors, not FastAPI's JSON, so the constraints match and the text differs.

**The cursor is a tagged id.** It is the last id seen, as `source:<id>` in base64url. Decoding accepts only what `encode_cursor` would produce, so a hand-made or altered cursor is refused.

**The size cap counts the page as JSON.** Each row counts at its JSON length, with 200 characters reserved for `total` and `next_cursor`. `next_cursor` is left out of the result on the last page rather than sent as null.

**The approval shows the call's arguments.** `add_source` shows its kind, target and interval. `change_source` takes only an `id`, so its card shows the `id` and the fields changed, not the kind and target.

**The tools are always offered by the worker.** The worker builds its `SourceStore` from the database it already holds, so there is no case where the store is missing, and the tools join the other toolsets unconditionally.

## Open questions

- Is the 25-row default right? A single-user dash probably has under 25 sources, so paging may rarely trigger. It costs little, and it keeps the tool correct if sources grow.
- Should `list_sources` also report the last error for a source that failed? The table doesn't store one today, so this change leaves it out.
- Routines (a separate proposal) and sources both run on a schedule. Should a source become a kind of routine, so one panel and one set of tools cover both? That would migrate the sources table and change the `sources` spec, so it belongs in a conversation with the maintainer, not in this change.
