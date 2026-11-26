## Context

`dash scrape` already checks the sources it is given in `SCRAPE_SOURCES` and the stored sources that are due, and the `atom` input turns each feed entry into one item with a stable id. The chart already carries `scrape.sources`. A source set there is checked, but the API only lists stored sources, so a person sees nothing in the Sources view for a feed that is running. The routines proposal has the same gap for the scheduled work Kubernetes already runs, and shows it as built in.

## Decisions

**Follow releases, not commits.** The commits feed produced one memory per commit, six in a day, most of them not something a person would want to hear about. A release is the maintainer saying "this is worth knowing", so one entry is one thing to remember.
- Alternative: the tags feed. It carries less than a release does, because a release has notes.

**Releases come from the tag pipeline that already exists.** `docker-publish.yml` builds and pushes the image on `v*` tags. A second workflow on the same tags creates the GitHub release with `gh release create --generate-notes`. It adds no dependency, needs only the workflow's own token, and keeps the version in one place: the tag.
- Alternative: release-please, which keeps a release pull request open and publishes when it merges. It also bumps versions and writes a changelog, but it adds a bot, a token and a second place where the version lives. It is worth it if releases become frequent, and is easy to move to later.
- Alternative: write each release by hand. Fine for the first one, but it is the step that gets skipped, and then the feed is empty again.

**Release notes are written for the person reading the feed, and a release is a note an instance will remember.** `.github/release.yml` groups notes by pull-request label and leaves out `chore` and dependency changes, so a release lists what a person could notice. This leans on the existing convention that `feat` is only for end-user-visible changes: if a pull request is labelled and titled that way, it shows up; if not, it does not. A release with nothing to list is better skipped than published empty.

**Cutting a release is a documented, small step.** Push a `v<version>` tag from `main`. The README says how, and says that the chart's `version` follows the tag, so that what the feed announces is what can be deployed. This is repository process, not dash's runtime behaviour, so it is a decision and tasks here, not a requirement in the `sources` spec.

**Config-defined sources are shown, not stored.** Copying them into the database would let a person pause or delete something the operator put in the chart, and the next deploy would put it back. They are listed with an `origin` of `config`, refuse changes with 409, and say where to change them.
- Alternative: seed them into the database at start. That is two copies of one fact.

**On by default, easy to turn off.** The point is that instances hear about upstream without anyone setting it up. The cost is an outbound GET and an embedding per release, which is why `upstream.feed.enabled` exists and why the feed URL can be changed. The Sources view says where each built-in source comes from, so nobody is surprised by it.

**A configured source has no integer id, so it is named by a key.** `GET /api/sources` returns every entry with the same fields. A stored source keeps its integer `id` and has `key` null; a configured one has `id` null and `key` `config:<kind>:<target>`, for example `config:atom:https://github.com/whatever/dash/releases.atom`. Stored ids do not change, so existing clients keep working, and a client that only reads `id` skips configured entries. `PATCH` and `DELETE` take the id or key as the last path segment. A key that names a configured source is refused with 409, and anything else that is not a stored id is 404, so the 409 is reachable rather than vacuous. `every_minutes` is null for a configured source, because `dash scrape` checks it on every run. `checked_at` is when the newest `update` timeline entry with that `kind:target` as its `source` was recorded, or null. Stored sources are listed first, by id, then configured ones in the order they are set. When a stored source has the same kind and target as a configured one, only the stored one is listed and it can be changed, because the operator has not been overridden: the configured source still runs. Posting a source identical to a configured one creates the stored one normally.

**The chart lists nothing when scraping is off.** `SCRAPE_SOURCES` is empty when `scrape.enabled` is false, so the Sources view does not show as built in a source nothing checks.

**The API needs the chart's list.** `SCRAPE_SOURCES` was set on the CronJob only. The chart now sets it in the shared configmap, which the CronJob also reads, so there is one source of truth and the API can list it without reading the cluster.

**No announcements yet.** A memory only helps if it is recalled, and recall is by relevance, so "you could update" will not be said unprompted. That is a routine's job ("each week, tell me what is new upstream"), and it should wait for routines rather than invent a second scheduler.

## Risks / Trade-offs

- **No upstream releases.** Until the maintainers publish them, the default feed is empty and the change does nothing. That is harmless, but it needs a maintainer to cut releases, for example from the chart version.
- **A fork follows the wrong project.** A fork that keeps the default follows upstream releases that may not match its code. The URL value is the way to point it at itself, and the Sources view shows what it follows.
- **Untrusted text.** A release note is text from outside, stored as a memory and later recalled into prompts. It is no different from any scraped page, but it is a reason to keep the router's fenced triage in mind for later.

## Open Questions

- Should this be on by default? On makes it useful with no setup; off makes every fetch something an operator chose.
- Will upstream publish GitHub releases, and from what: a tag by hand, or release-please once releases are frequent?
- Which labels group the notes, and does the repository use them today? If not, group by the Conventional Commit prefix of the pull request title instead.
- Should a built-in source be pausable without editing the chart, for an operator who wants it quiet for a while?
