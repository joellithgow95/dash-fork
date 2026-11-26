## 1. Storage and firing

- [ ] 1.1 Migration: `routines` table, and a nullable routine id on conversations
- [ ] 1.2 A claim statement that picks due routines with `SKIP LOCKED` and sets the next run in the same statement
- [x] 1.3 A sweep step that claims and enqueues a `routine` job with an id from the routine and the due time
- [x] 1.4 Worker handling: create the conversation in the routine's mode, skip if the previous run is going, run the agent turn, leave an inbox message on failure or with `notify_always`
- [x] 1.5 A `routine` action in the router

## 2. API and UI

- [x] 2.1 Routes to list, create, change, delete and run a routine, with the validation in the spec
- [x] 2.2 The built-in `scrape` and `dream` entries in the list, read-only, with schedules from settings and the chart
- [ ] 2.3 A Routines view: next and last run, owner, expiry, pause, run now, renew, delete, and the built-ins
- [ ] 2.4 Show the routine's name on the conversations it started

## 3. Agent tools

- [x] 3.1 `schedule_routine`, `list_routines` and `cancel_routine`
- [x] 3.2 Always ask for `schedule_routine`, and exclude it from rules saved by "Allow always"
- [x] 3.3 Leave `schedule_routine` out of the tools offered to a run started by a routine
- [x] 3.4 Enforce the floor, the cap and the 7-day expiry for agent-created routines

## 4. Tests

- [ ] 4.1 Two workers sweeping at once start a due routine once
- [x] 4.2 A re-enqueue of the same fire is dropped
- [x] 4.3 A missed run fires once, and a running routine skips its next fire
- [x] 4.4 A fired run that needs approval parks in the inbox and resumes after an answer
- [x] 4.5 Time zone handling across a daylight-saving change
- [x] 4.6 The agent's `leave_message`, a failure and `notify_always` each leave the right inbox message
- [x] 4.7 The built-ins are listed and cannot be changed
