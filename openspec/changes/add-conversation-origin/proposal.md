## Why

The conversation list mixes a person's own chats with conversations the system starts: the nightly dream, GitHub PR reviews and routine runs. A client that wants to show them apart has to guess from titles such as `Dream 2026-11-08 03:00`, which breaks as soon as a title changes. Each conversation should say where it came from.

## What Changes

- Add an `origin` to every conversation: `chat`, `dream`, `review` or `routine`. It is set when the conversation is created and never changes.
- Return `origin` on the conversation list, on a single conversation and on creation, next to every existing field.
- Let the conversation list be narrowed by one or more origins and by a title search, and let the caller ask for up to 200 conversations.
- Label existing conversations once, in the migration, where their origin can be told from the data. The rest stay `chat`.
- Nothing is **BREAKING**. A caller that sends no parameters gets the same list as before, with one more field per item.

Out of scope: the web UI, changing a conversation's origin, and pagination beyond the limit.

## Capabilities

### Modified Capabilities

- `chat`: conversations carry an origin, and the list can be filtered and sized.

## Impact

- Code: a `conversations.origin` column and migration 0013, an `Origin` enum, an `origin` argument on `Store.create_conversation`, and the dream, review and routine paths that pass it.
- API: `GET /api/conversations` gains `origin`, `q` and `limit`; three responses gain `origin`.
- Data: existing rows are labelled best-effort, as `design.md` describes.
