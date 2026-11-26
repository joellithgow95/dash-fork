## MODIFIED Requirements

### Requirement: The wiki is a repository of markdown pages

When `WIKI` is `on`, the wiki SHALL be the built-in hub `wiki`. It SHALL hold one markdown file per page in a single flat directory, an `_index.md`, and a `WIKI.md` describing the format that the system writes before every write run. A page SHALL start with frontmatter holding a `name` equal to its file name without `.md` and a non-empty `description`.

#### Scenario: Seeding

- **WHEN** the worker starts with the wiki on, and neither the `wiki` hub nor `/config/shared/wiki` exists
- **THEN** the hub is created holding `WIKI.md` and an `_index.md` and no other file

#### Scenario: Moving an existing wiki

- **WHEN** the worker starts and `/config/shared/wiki` holds a repository but the `wiki` hub does not exist
- **THEN** the hub is created as a bare clone of the old repository, so its `main` is the old history with nothing added, and the old directory is renamed `wiki.moved`

### Requirement: Chat reads the wiki read-only

A chat turn SHALL have the `wiki` hub at `wiki/` in its workspace, read-only, refreshed atomically via symlink swap whenever `wiki.git`'s `HEAD` advances before a command (without mutating a frozen clone in place), and the tools `read_wiki` (a page by name, the index by default) and `search_wiki` (lines containing a phrase), which SHALL read that clone and run without approval. The system SHALL tell the agent to read the index first for questions about the person and to name the pages it used.

#### Scenario: A question about the person

- **WHEN** a person asks where they live and the wiki has a page for it
- **THEN** the agent can read that page with `read_wiki` without approval, and a plain write to `wiki/` is refused

#### Scenario: A name that is not a page

- **WHEN** the agent calls `read_wiki` with `../etc/passwd`
- **THEN** the tool refuses the name and reads no file

#### Scenario: A dream ran during a long chat

- **WHEN** a conversation started yesterday and a dream published `oakland.md` overnight
- **THEN** the conversation's next command finds `wiki/oakland.md`

### Requirement: A failed dream is read again

The system SHALL move the last-dream time forward only when a dream finishes and its publish to the `wiki` hub succeeds. A dream that fails, is stopped, waits for an approval, or whose publish conflicts SHALL leave it unchanged.

#### Scenario: A failed commit

- **WHEN** committing the wiki fails
- **THEN** the next dream reads the same conversations and memories again

#### Scenario: A conflicting publish

- **WHEN** a dream's publish conflicts and the hub is left unchanged
- **THEN** the next dream reads the same conversations and memories again

### Requirement: Every dream leaves a trace

A dream SHALL run as a conversation titled `Dream <date>` with its own writable clone of the `wiki` hub at `wiki/`. When it finishes, the system SHALL commit all changes in one commit and publish it to the hub: fetch, rebase and push, retrying a lost race up to three times. It SHALL lint the pages after the rebase and before the push. If the publish changed anything, conflicted, or the lint found problems, it SHALL leave an inbox note holding the diffstat, the conflicting pages and the problems.

#### Scenario: A dream changes a page

- **WHEN** a dream adds `oakland.md`
- **THEN** the `wiki` hub has one new commit and the inbox note lists `oakland.md`

#### Scenario: A dream changes nothing

- **WHEN** a dream changes no file and the lint is clean
- **THEN** there is no new commit and no inbox note

#### Scenario: Another writer published first

- **WHEN** a dream and another writer change the same line of `oakland.md`, and the other publishes first
- **THEN** the hub keeps the other writer's commit, and the dream's inbox note names `oakland.md` as conflicting

#### Scenario: A large wiki

- **WHEN** the wiki's pages add up to more than 20,000 characters
- **THEN** the lint sees every page, and the inbox note lists no page as missing that the hub holds

### Requirement: The API lists wiki pages

`GET /api/wiki` SHALL return a JSON list of `{name, title, updated_at, chars}` for each page on the `wiki` hub's `main`, read through the files service and sorted by name. `title` SHALL be the first `# ` heading in the page, or the name if it has none. `updated_at` SHALL be the time of the last commit that touched the page. The list SHALL be empty when the wiki is off, and the response SHALL be 503 when the files service can't be reached.

#### Scenario: Pages with and without a heading

- **WHEN** `oakland` starts with `# Home` and `_index` has no heading
- **THEN** the list has `_index` titled `_index` and `oakland` titled `Home`, in that order

#### Scenario: Wiki off

- **WHEN** the wiki is off
- **THEN** the response is `[]`

### Requirement: The API reads a wiki page

`GET /api/wiki/{name}` SHALL return `{name, title, content, updated_at}` for the page on the `wiki` hub's `main`, read through the files service, and 404 when there is none. A name that is not letters, digits, `-` and `_` SHALL get 404 without a lookup. The API SHALL NOT hold the sandbox key.

#### Scenario: A page

- **WHEN** a client requests `/api/wiki/oakland`
- **THEN** the response holds its name, title, text and last change time

#### Scenario: No such page

- **WHEN** a client requests `/api/wiki/missing` or `/api/wiki/bad.name`
- **THEN** the response is 404

## REMOVED Requirements

### Requirement: The worker mirrors the wiki into Postgres

**Reason:** A second copy of the wiki drifted from the hub. On 2026-11-24 the copy lost 14 pages the repository still held.

**Migration:** `/api/wiki` reads the hub through the files service. Migration 0019 drops `wiki_pages`.
