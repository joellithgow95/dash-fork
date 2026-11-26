## 1. Cleanup

- [x] 1.1 Add the shell that lists old session directories and the shell that deletes given ones. Verify: tests that run the real shell in a temp tree with git, for frozen mounts, links to shared directories, a young directory, hidden, non-UUID and plain entries.
- [x] 1.2 Add `Store.existing_conversations`. Verify: a test on Postgres with a kept, a deleted and an unknown id.
- [x] 1.3 Reconcile from the worker sweep once an hour, 20 directories at most, and log failures. Verify: tests with fakes for the diff, the batch cap, the hourly limit and a failing sandbox or store.
- [ ] 1.4 Run it against the real sandbox pod over ssh. Verify: not done; the scripts ran only in a local shell.
