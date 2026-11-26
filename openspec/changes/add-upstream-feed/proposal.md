## Why

An instance of dash only learns about the world through sources a person adds. Nothing tells it, or the people using it, that upstream dash shipped something new. A person who installed dash months ago never hears that it can now browse a wiki or run routines, so they never ask for it and never update.

Dash can follow its own releases like any other feed: each release becomes one memory, so the agent can mention what is new when it is relevant. This change proposes that, with a clear way to turn it off, because every item costs an embedding call and an instance should choose what it fetches.

## What Changes

- The chart follows the upstream releases feed by default: `atom:https://github.com/whatever/dash/releases.atom` is added to the sources `dash scrape` checks. A chart value turns it off or points it somewhere else, for a fork.
- Sources named in the chart (`SCRAPE_SOURCES`) are listed by `GET /api/sources` as built in: read-only, marked as coming from config, with when each last produced an item. The web app shows them with that label and no pause or remove.
- A GitHub release is published when a `v*` tag is pushed, with notes generated from the merged pull requests and grouped so that only changes a person would notice are listed. The tag already builds the image; this adds the release, so the feed has something in it.
- The agent is not told to announce releases. A release is stored as a memory like any other update, and is recalled when it is relevant.
- Nothing is **BREAKING**. An instance that sets the value to off behaves as it does today.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `sources`: sources named in the chart are listed as built in and cannot be changed through the API, and the chart can add the upstream releases feed.

## Impact

- Code: a release workflow and release-notes config under `.github/`, the settings (`SCRAPE_SOURCES` read by the API as well as `dash scrape`), `GET /api/sources`, the sources route guards, the chart's values, configmap and scrape template, and the Sources view.
- Operators: a new value `upstream.feed.enabled` (default true) and `upstream.feed.url`. With it on, the CronJob makes one public GET to github.com per run. Nothing about the instance is sent.
- Cost: one embedding call per new release, and one cheap triage call if the router's triage is on. Releases are rare, so the cost is small, but it is not zero.
- Out of scope: telling people to update, comparing versions, checking the running version against the latest, and a routine that summarises what is new. Those build on this and are better as their own changes once routines exist.
- Precondition: upstream has to publish GitHub releases. At the time of writing the repository has none and no tags, so the feed is empty until the first `v*` tag is pushed.
