## Why

The page is one script with no build, written before chat had an agent, approvals or a workspace. It cannot show what needs a decision, it has no thread view, and it is hard to use on a phone, which is where approvals get answered.

## What Changes

- Replace the page with a web app built from `webui/app` (Lit and TypeScript, bundled by esbuild in the image). The classic page and its scripts are removed.
- Add an Inbox, the home view: approvals and messages from the agent, grouped by conversation, with conversations that are running shown among them. Approvals are answered on the card.
- Open a conversation as a thread pane beside the Inbox, or over it on a phone. It streams the reply, shows tool calls, and has a picker for the hubs and repositories the conversation loads.
- Add a Timeline of every job, and views for Memories, Apps, Sources and Approval rules.
- Serve the app at every client path, and answer 503 with how to build it when the bundle is missing.
- No new endpoints and no new settings. Everything it shows comes from routes that already exist.

## Capabilities

### New Capabilities

- `web-ui`: the views, how a conversation streams and is answered in them, and how the server serves them.

### Modified Capabilities

None.

## Impact

- Code: `webui/app`, the Dockerfile's web app stage, `web.py` (client paths and the index), `tests/test_web.py`. `static/app.js`, `index.html`, `style.css`, `lib.js` and `inputs/` are deleted.
- Operators: the image builds the app; running from a checkout needs `npm run build` in `webui/app`. There is no setting to fall back to the old page.
- Out of scope: a recalled memory's source, date and distance (the job event carries only its text), Pipeline, Projects, Routines, Wiki and agent telemetry views, a browser for the memory wiki or sandbox files, and push notifications.
