# workspace-sessions Specification

## Purpose

Keep the sandbox volume from filling with the workspaces of conversations that no longer exist.

## ADDED Requirements

### Requirement: Deleted conversations lose their sandbox directory

The worker SHALL, from its sweep and at most once an hour, delete each directory under the sessions root whose name is a UUID that is not a conversation and which has not changed for 24 hours. It SHALL delete at most 20 per run, and a failure SHALL be logged and SHALL NOT fail the sweep.

#### Scenario: An orphan is removed

- **WHEN** a conversation is deleted and its directory is more than 24 hours old
- **THEN** the next hourly run removes the directory, including mounts frozen read-only

#### Scenario: A live conversation is kept

- **WHEN** a directory's name is the id of an existing conversation
- **THEN** it is kept however old it is

#### Scenario: A young directory is kept

- **WHEN** a directory has no conversation but changed within 24 hours
- **THEN** it is kept

#### Scenario: Other names are kept

- **WHEN** a directory name is not a UUID or starts with a dot
- **THEN** it is never listed or removed

#### Scenario: A backlog

- **WHEN** 25 orphans are old enough
- **THEN** one run removes 20 and the next hourly run removes the other 5

#### Scenario: Once an hour

- **WHEN** the sweep runs again within an hour of a run
- **THEN** the sandbox is not asked again

#### Scenario: A failure

- **WHEN** the sandbox command or the database query fails
- **THEN** the failure is logged and the sweep still expires approvals and fires routines

### Requirement: Removal never reaches beyond the session directory

Removing a session SHALL leave hubs, mirrors and shared directories unchanged, including their contents and permissions, when the session links to them or shares files with them.

#### Scenario: Links and shared objects

- **WHEN** a removed session has a read-write shared mount and clones of a hub and a mirror
- **THEN** the shared directory, the hub and the mirror keep their files and permission bits, and the hub still passes `git fsck`
