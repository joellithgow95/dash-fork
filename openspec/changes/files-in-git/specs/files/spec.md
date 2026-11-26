# files Specification

## Purpose

Let the API and web UI read any file in any hub (its tree, contents at any version, history and diffs) from one read-only service, without copying content into Postgres.

## ADDED Requirements

### Requirement: A read-only files service runs beside the sandbox

When the sandbox is deployed with `networkPolicies.enabled`, the chart SHALL add a `files` container to the sandbox pod that runs `dash files` (with `git` installed in the runtime image and `-c safe.directory=*` on every git call), mounts the sandbox volume read-only, and listens on a port that the sandbox NetworkPolicy admits only from `dash-api`. Compose SHALL run the same service with the sandbox volume read-only. The service SHALL read only bare repositories under `/config/hubs` and only through git objects, never a checked-out working tree.

#### Scenario: Another pod calls the service

- **WHEN** a pod other than `dash-api` connects to the files port
- **THEN** the connection is refused by the NetworkPolicy

#### Scenario: No network policies

- **WHEN** the chart is rendered with `networkPolicies.enabled` false
- **THEN** no `files` container is created and `/api/files` answers 503

### Requirement: The API lists the hubs it can read

`GET /api/files` SHALL return `[{name, summary, builtin}]` for the built-in hubs `wiki` and `artifacts` and every hub in the catalog, sorted with built-ins first. It SHALL answer 503 when `FILES_URL` is unset or the service can't be reached.

#### Scenario: A catalog with one hub

- **WHEN** the catalog holds the hub `toolhead`
- **THEN** the list is `artifacts`, `wiki`, `toolhead`, with the first two marked built-in

### Requirement: The API lists a hub's files

`GET /api/files/{hub}/tree` SHALL return the entries at `path` (default the root) on `rev` (default `main`) as `[{path, type, size, content_type}]`, where `type` is `file`, `dir` or `symlink`. It SHALL list at most 5,000 entries and say when it stopped early. An unknown hub, path or revision SHALL return 404.

#### Scenario: A symlink in a hub

- **WHEN** a hub's tree holds a symlink `notes -> /etc`
- **THEN** it is listed with type `symlink` and its target is never read

### Requirement: The API serves a file's bytes at any version

`GET /api/files/{hub}/raw?path=&rev=` SHALL return the file's bytes at `rev` (default `main`). `Content-Type` SHALL come from the path's extension through an allowlist (markdown, HTML, SVG, plain text and code, CSV, JSON, PNG, JPEG, GIF, WebP, PDF). HTML, SVG, and any non-allowlisted extension SHALL carry `Content-Disposition: attachment` (unknown extensions as `application/octet-stream`) so opening `/raw` in a browser can never execute scripts on dash's origin. Every `/raw` response SHALL carry `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`, and `Content-Security-Policy: default-src 'none'; frame-ancestors 'self'`. A file larger than `FILES_MAX_BYTES` (default 10,000,000) SHALL return 413.

#### Scenario: An image

- **WHEN** a client requests `raw?path=toolhead/render.png`
- **THEN** the response is the PNG's bytes as `image/png` with `nosniff` and `default-src 'none'; frame-ancestors 'self'`

#### Scenario: Raw HTML cannot run on dash's origin

- **WHEN** a client requests `raw?path=toolhead/explainer.html`
- **THEN** the response carries `Content-Disposition: attachment`, `nosniff`, and `Content-Security-Policy: default-src 'none'; frame-ancestors 'self'`

#### Scenario: An unknown type

- **WHEN** a client requests `raw?path=build/out.bin`
- **THEN** the response is `application/octet-stream` with `Content-Disposition: attachment`

### Requirement: Paths and names are checked before any read

The service and the API SHALL refuse with 404, without running git, a hub that is not built in or in the catalog, and with 400 a path that is absolute, contains `..` or a NUL, or a revision that is not `main`, `main~N`, or a 7–40 character lowercase hex commit id. Every git command SHALL pass `--` before the path so a path starting with `-` is never parsed as a flag.

#### Scenario: Traversal

- **WHEN** a client requests `raw?path=../../hubs/other.git/config`
- **THEN** the response is 400 and nothing is read

### Requirement: The API serves a file's history and diffs

`GET /api/files/{hub}/log?path=` SHALL return up to 500 commits that touched the path, newest first, as `{rev, time, summary, version, status}`, where `status` is `added`, `modified`, or `deleted` and `version` is anchored to the total commit count touching the path (`git rev-list --count`) so history past 500 commits does not shift version numbers. `GET /api/files/{hub}/diff?path=&from=&to=` SHALL return a unified diff of a text file between two revisions, and 415 for a file the allowlist doesn't mark as text.

#### Scenario: Three versions

- **WHEN** three commits changed `q4-plan/plan.md`
- **THEN** the log lists them newest first with versions 3, 2 and 1

### Requirement: HTML and SVG previews are isolated from dash's origin

`GET /api/files/{hub}/preview?path=&rev=` SHALL serve an HTML or SVG file with:
- `Content-Security-Policy: sandbox allow-scripts allow-forms allow-downloads; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'`
- `X-Content-Type-Options: nosniff`
- `Referrer-Policy: no-referrer`
- `X-Frame-Options: SAMEORIGIN`
- `Cache-Control: no-store`

and 415 for any other type. The web UI SHALL render these previews inside an `<iframe sandbox="allow-scripts allow-forms allow-downloads">` without `allow-same-origin`.

#### Scenario: An HTML file in a project hub

- **WHEN** a browser opens the preview of `toolhead/explainer.html`
- **THEN** the response carries the strict CSP and `nosniff`, and the UI shows it in an opaque-origin iframe
