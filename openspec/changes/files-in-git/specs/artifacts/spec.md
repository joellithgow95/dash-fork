## MODIFIED Requirements

### Requirement: Artifacts are stored with immutable version history

The system SHALL keep each artifact as one file at `<id>/<file name>` in the built-in `artifacts` hub, and a row in Postgres holding metadata only: a URL-safe `id`, a `title` (1–200 characters), `kind`, optional `language`, `current_version`, `hub`, `path`, an optional `conversation_id`, and timestamps. The row SHALL NOT hold the file's content. `kind` SHALL be derived from the file name (`markdown`, `html`, `svg`, `code`, `csv`, `json`, `image`, `pdf`, or `file`) and stored on the row so listing and filtering stay in Postgres. When created inline without a workspace `path`, `<file name>` SHALL be derived from the title slug and extension for `kind`/`language` (falling back to `artifact.<ext>`). Its versions SHALL be the commits on the hub's `main` that touched the path, numbered from 1 at the oldest. Each version SHALL have a `summary` (the commit message, at most 300 characters) and SHALL record the conversation and message that made it, when there is one. An update or rollback whose bytes match `HEAD` SHALL return the current version without creating an empty commit. On create, the git push SHALL succeed before inserting the Postgres row; on delete, the Postgres row SHALL be deleted before committing removal in git. A file SHALL be at most `FILES_MAX_BYTES`.

#### Scenario: Creating an artifact

- **WHEN** an artifact is created with the title "Q4 plan" and markdown content
- **THEN** `artifacts` holds a row with its hub and path and no content, and the hub has one commit adding that path

#### Scenario: Updating an artifact appends a new version

- **WHEN** a new version is added to an artifact at version 1
- **THEN** the hub has a second commit touching the path, the artifact reports version 2, and version 1's bytes are unchanged at its commit

#### Scenario: Rolling back is append-only

- **WHEN** a client rolls an artifact at version 3 back to version 1
- **THEN** a fourth commit restores version 1's bytes, and the artifact reports version 4

### Requirement: Artifacts API serves metadata, versions, raw downloads and previews

The system SHALL expose on `dash-api`:
- `GET /api/artifacts` (optional filters: `conversation_id`, `kind`, `q`, `limit`)
- `POST /api/artifacts` (201; text content)
- `GET /api/artifacts/{id}` (optional `version` query param; returns detail + version list from the hub's log)
- `PATCH /api/artifacts/{id}` (rename title)
- `DELETE /api/artifacts/{id}` (204; removes the row and commits the file's removal, so its history stays in the hub)
- `GET /api/artifacts/{id}/versions` and `GET /api/artifacts/{id}/versions/{version}`
- `POST /api/artifacts/{id}/versions` (201)
- `POST /api/artifacts/{id}/rollback` (201)
- `GET /api/artifacts/{id}/raw` (optional `version`; served as `GET /api/files/{hub}/raw` serves it)
- `GET /api/artifacts/{id}/preview` (optional `version`; served as `GET /api/files/{hub}/preview` serves it, returning 415 for non-HTML/SVG types)

Unknown artifact IDs or version numbers SHALL return 404. When `FILES_URL` is unset or unreachable, `/api/artifacts` SHALL answer 503. The API SHALL hold no sandbox access of its own. A request that writes to the hub SHALL queue an `artifact_write` job for the worker and wait up to 30 seconds for its result, answering 504 if none arrives. The job SHALL still finish, and its `artifact` event SHALL still be emitted.

#### Scenario: Reading an older version

- **WHEN** a client requests `GET /api/artifacts/{id}?version=1` on a v2 artifact
- **THEN** the response returns version 1's content while listing both versions in history

#### Scenario: Deleting an artifact keeps its history

- **WHEN** a client calls `DELETE /api/artifacts/{id}`
- **THEN** the response is 204, later reads return 404, and the hub's log still holds the file's commits

#### Scenario: A binary artifact

- **WHEN** a client requests the raw content of an artifact whose path ends in `.pdf`
- **THEN** the response is the PDF's bytes as `application/pdf`

### Requirement: The web UI provides an Artifacts library and main-column viewer

The Lit web app SHALL expose an Artifacts entry under Knowledge in the navigation rail, a right-strip Artifacts panel, a library view at `/artifacts`, and a main-column viewer at `/artifacts/{id}` beside the chat drawer. The viewer SHALL support Preview, Source and Diff modes for text, an image view for images, the browser's viewer for PDFs, and a download for any other file, along with version switching, rollback, copy, download, fullscreen, delete, and targeting the chat composer to ask about the artifact.

#### Scenario: Iterating on an artifact beside chat

- **WHEN** a user opens an artifact at `/artifacts/{id}` with a chat open in the right drawer and asks dash to update it
- **THEN** the viewer refreshes automatically to the new version when the `artifact` event arrives

#### Scenario: An image artifact

- **WHEN** a user opens an artifact whose file is `render.png`
- **THEN** the viewer shows the image and offers its earlier versions

## REMOVED Requirements

### Requirement: HTML and SVG previews are isolated from dash's origin

**Reason:** The same rules now apply to every HTML and SVG file in any hub, so they move to the `files` capability unchanged.

**Migration:** `GET /api/artifacts/{id}/preview` is served by the files preview and keeps every header.
