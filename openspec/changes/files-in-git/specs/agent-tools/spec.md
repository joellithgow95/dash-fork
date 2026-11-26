## MODIFIED Requirements

### Requirement: The agent can publish a sandbox workspace file as an artifact

When the sandbox is configured, `create_artifact` and `update_artifact` SHALL accept a relative `path` inside the conversation's sandbox workspace instead of inline `content`. When `SANDBOX_HOST` is unset, artifact tools SHALL be withheld (as `wiki_tools` and `hub_tools` are). The system SHALL copy the file into a clone of the `artifacts` hub inside the sandbox, commit it and publish it, without passing its bytes through the worker or a tool argument. Any file type SHALL be accepted up to `FILES_MAX_BYTES`. Paths escaping the workspace directory, absolute paths, missing files and oversized files SHALL be refused. Publishing SHALL need no approval except in `manual` mode.

#### Scenario: Publishing a generated HTML file from the sandbox

- **WHEN** the agent writes `report.html` in the session workspace and calls `create_artifact(title="Report", path="report.html")`
- **THEN** the artifact is created as `<id>/report.html` in the `artifacts` hub with the full file

#### Scenario: Publishing an image

- **WHEN** the agent renders `render.png` in its workspace and calls `create_artifact(title="Toolhead render", path="render.png")`
- **THEN** the artifact's kind is `image` and its raw content is the PNG's bytes

#### Scenario: Path traversal is refused

- **WHEN** the agent passes `path="../other/secret.txt"`
- **THEN** the call is refused without reading the file

#### Scenario: Too large

- **WHEN** the agent publishes a 40 MB video with the default cap
- **THEN** the call is refused and says the limit, and the hub is unchanged
