## Why

Some workflow steps don't need a model. The morning paper is the example: the agent writes the day's PDF into a folder, and then something has to deliver that folder to the Kindle the same way every day. Asking the model to do the delivery means it rediscovers the details each run, spends a turn on it, and can get it wrong. A script that has been read and approved once does it the same way every time.

## What Changes

- **A step is `agent` or `script`.** An agent step is what steps are today: a turn on its title and detail. A script step runs one file from a hub in the run's workspace, with no model.
- **Scripts live in a hub, pinned to a commit.** A script step names a `hub`, a `path` (a `.py` or `.sh` file) and a `commit`. The run loads the hub read-only and runs the file as it was at that commit.
- **Publishing is the approval.** A hub only holds what `publish_hub` merged, and that asks a person. A commit nobody published isn't in the hub, so the step fails instead of running it. A changed script is a new commit, so the workflow has to be changed to run it, which is another approval when the agent does it.
- **The walk treats a script like a turn.** The worker runs the script, records its exit code and output in the thread, and marks the step done when it exits 0. A non-zero exit stops the walk like a failed turn: the step stays in progress, the thread stays open, and the inbox gets a message.
- **Later steps see the result.** The script's output is added to the run's history, so the next agent step can read it.
- **The Workflows form** lets a step be a script, with the hub, path and commit.

Out of scope:
- Arguments, environment and secrets for scripts. A script reads the run's workspace, where earlier steps leave files.
- Branching between steps. Steps stay an ordered list.
- Files a run produces, as things the person can open. The hub and the workspace hold them for now.

## Capabilities

### Modified Capabilities

- `workflows`: a step has a kind, and the walk runs script steps in the sandbox.

## Impact

- Code: the step model, the worker's walk, and the step editor in the web app. The worker gets the workspaces it already builds for the agent's tools.
- No migration: steps are stored as JSON, and a step without a kind is an agent step.
- Security: a script runs in the same sandbox, with the same profile, as the agent's commands in that run. It runs only code a person approved into a hub, at the commit the workflow names.
