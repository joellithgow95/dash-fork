## 0. Releases

- [ ] 0.1 Add a workflow that creates a GitHub release with generated notes when a `v*` tag is pushed, and `.github/release.yml` that groups the notes and leaves out `chore` and dependency changes. Verify: push a tag on a fork or a test repository and read the release it creates; check that a tag with nothing noteworthy does not publish an empty release.
- [ ] 0.2 Document how to cut a release in the README: the tag, how the chart version follows it, and what the feed then announces. Verify: someone who has not done it can follow it.

## 1. Chart and settings

- [x] 1.1 Add `upstream.feed.enabled` (default true) and `upstream.feed.url` to the chart values, and set `SCRAPE_SOURCES` in the shared configmap from `scrape.sources` plus the upstream feed when enabled. Verify: `helm template` with the value on, off and with a custom URL.
- [x] 1.2 Read `SCRAPE_SOURCES` in the API's settings. Verify: a settings test with and without the variable.

## 2. API

- [x] 2.1 List the configured sources from `GET /api/sources` with `origin` `config`, their kind and target, and when each last produced an item. Verify: API tests with stored and configured sources together, and with a configured source that duplicates a stored one.
- [x] 2.2 Refuse changes and deletes of a configured source with 409. Verify: API tests for each route.

## 3. Web app

- [ ] 3.1 Show configured sources with a "set in config" label and no pause or remove. Verify: in a browser with one stored and one configured source.

## 4. Docs

- [ ] 4.1 Document `upstream.feed.*` and what the default fetches in the README. Verify: the README says what is sent (nothing about the instance) and how to turn it off.
