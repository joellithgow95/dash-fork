## ADDED Requirements

### Requirement: A step is an agent step or a script step

Each workflow step SHALL have a `kind` of `agent` or `script`, and a step stored without one SHALL be an agent step. A script step SHALL name a `hub` the workspace catalog holds, a `path` of plain names ending `.py` or `.sh`, and a `commit` of 7 to 40 hex characters. A step that breaks these rules SHALL be refused with 422 by the API and refused by `save_workflow`.

#### Scenario: An old step

- **WHEN** a workflow stored before steps had a kind is read
- **THEN** each of its steps is an agent step

#### Scenario: A script in a hub the catalog lacks

- **WHEN** a client saves a workflow with a script step in the hub `secret`, which the catalog does not hold
- **THEN** the response is 422

### Requirement: A run loads the hubs its scripts live in

Opening a run SHALL add each script step's hub to the thread's mounts, read-only, unless the workflow already mounts it.

#### Scenario: A script hub not in the workflow's mounts

- **WHEN** a run opens for a workflow with no mounts and a script step in the hub `ops`
- **THEN** the thread has `ops` loaded read-only

### Requirement: A script step runs its file at the pinned commit

When the walk reaches a script step, the worker SHALL run the step's file as it was at the step's commit in the run's clone of the hub, from the workspace root, with `python3` for `.py` and `sh` for `.sh`, and without a model turn. It SHALL store the exit code and the end of the output as an assistant message, and add them to the run's history as the step's reply. An exit code of 0 SHALL mark the step done and continue the walk.

#### Scenario: A script between two agent steps

- **WHEN** a run walks an agent step, a script step that exits 0, and an agent step
- **THEN** two model turns run, the script runs once between them, the last turn's history holds the script's output, and the thread resolves

### Requirement: A script that fails stops the walk

A script step that exits non-zero, can't be read at its commit, or has no sandbox to run in SHALL stop the walk: the step stays `in_progress`, the conversation stays open, and the inbox gets a message saying why.

#### Scenario: An unpublished commit

- **WHEN** a script step names a commit the hub does not hold
- **THEN** the script does not run, the step stays `in_progress` and the inbox gets a failure message
