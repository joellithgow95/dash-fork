## 1. Steps

- [x] 1.1 Give a step a kind, and check script steps. Verify: tests for an old step, a bad hub, a bad path and a bad commit.
- [x] 1.2 Load script hubs when a run opens. Verify: a test with a hub not in the workflow's mounts.

## 2. Walk

- [x] 2.1 Run a script step in the sandbox at its commit and record the result. Verify: a test with agent, script, agent steps.
- [x] 2.2 Stop the walk on a failed script. Verify: tests for a non-zero exit, an unreadable commit and no sandbox.

## 3. Web app

- [x] 3.1 Let a step be a script in the Workflows form, and show it in the workflow. Verify: by eye (pending: on the deployed build).

## 4. Checks

- [x] 4.1 Ruff, pyright and the tests pass, the web app builds, and `openspec validate --all --strict` passes.
