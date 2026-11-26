## Context

`add-workflows` gave a workflow ordered steps that the worker walks one turn at a time. Hubs are git repositories in the sandbox: a bare repository per hub holds what was published, and each conversation's workspace gets its own clone of it. `publish_hub` is the only way a change reaches the bare repository, and it always asks a person.

## Decisions

**A step has a `kind`, `agent` by default.** Existing steps have no kind and stay agent steps, so nothing is migrated.

| Field | Agent step | Script step |
|---|---|---|
| `title` | yes | yes |
| `detail` | what to do | what the script is for, shown to people |
| `hub`, `path`, `commit` | none | required |

**Run the file as it was at the pinned commit.** The worker reads it with `git show <commit>:<path>` from the run's clone of the hub, writes it to a hidden file in the workspace, and runs it with `python3` for `.py` and `sh` for `.sh`, from the workspace root. The clone only has published commits, so an unpublished one fails at `git show`.
- Alternative: run the file at the hub's head. Simpler, but then a published edit changes what every workflow does without anyone looking at the workflow.

**The run loads the hub.** Opening a run adds each script step's hub to the thread's mounts, read-only, unless the workflow already mounts it.

**A script step is a step of the walk.**

```mermaid
flowchart TD
    next{"Next open step"} -- agent --> turn["One turn on the step"]
    next -- script --> run["Run the file at its commit"]
    run --> code{"Exit code"}
    code -- 0 --> done["Record the output, mark the step done"] --> next
    code -- other --> stop["Record the output, leave the step in progress, tell the inbox"]
```

- The output (the last 4,000 characters) is stored as an assistant message headed with the file, the commit and the exit code, so the thread shows it.
- The same text goes into the run's history as the reply to "Step N of M", so the next agent step reads it.
- The sandbox's own command limit applies to a script, as it does to `run_command`.

**Validation.** A script step's `hub` must be in the workspace catalog, its `path` a relative path of plain names ending `.py` or `.sh`, and its `commit` 7 to 40 hex characters. The API and `save_workflow` refuse anything else.

## Risks / Trade-offs

- **A script can do anything the sandbox can.** It is code a person approved into a hub, but approving a diff is not a sandbox. The script runs with the profile the run's own commands get, no more.
- **A run without a sandbox can't run scripts.** The step fails with that reason, like any failed step.
