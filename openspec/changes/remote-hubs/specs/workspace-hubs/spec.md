## ADDED Requirements

### Requirement: Read remote project hubs

A catalog hub with a Gitea upstream SHALL use a cached copy of the upstream's `main` branch for browsing and mounts. Remote hubs SHALL reject writable mounts and publishing. The files service SHALL keep upstream credentials out of Git URLs and the agent container.

#### Scenario: Upstream is temporarily unavailable

- **WHEN** refresh fails after a successful fetch
- **THEN** Files and read-only mounts continue to use the cached commits

### Requirement: Open the original of a remote file

Files SHALL offer an original download for remote files using Gitea's media route at the resolved commit. A Git LFS pointer SHALL be opened through that route.

#### Scenario: Select an earlier version of an LFS file

- **WHEN** the user selects a prior revision and opens the original
- **THEN** the link identifies that commit and file path so Gitea can return the matching version
