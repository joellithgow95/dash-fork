## Why

Dash ran every turn on one model, `AGENT_MODEL`. Trying another one, on a home GPU, a laptop or a second model at the same provider, meant redeploying, and it changed the model for every conversation at once. A conversation already chooses its mode. It should choose its model the same way.

The first version of the list only took OpenAI-compatible endpoints, so every choice needed a URL. The default model has never needed one: it is a Pydantic AI model string such as `bedrock:global.anthropic.claude-opus-5-5`, sent with the credentials the worker already holds. A second Bedrock model could then only be listed through Bedrock's OpenAI-compatible endpoint, with a second credential for the same account. A choice should be written the way the default is.

## What Changes

- **A model list in configuration.** `AGENT_MODELS` holds the models a conversation can pick besides the default. Each has an `id`, an optional `label`, a `model`, and optionally a `base_url` and an `api_key_env`.
- **A choice is a Pydantic AI model string, or a model at an OpenAI-compatible API.** Without a `base_url`, `model` is a model string, as `AGENT_MODEL` is. With one, `model` is the name to ask that API for, as with `AGENT_BASE_URL`.
- **A conversation records its model.** It is empty for the default. `GET /api/models` lists the choices and `PUT /api/conversations/{id}/model` sets or clears one.
- **The default is the fallback.** A conversation whose model is no longer in the list runs on the default, and so does the dream.
- **The web app shows a picker** beside the mode in a thread, only when there is a model to pick besides the default.
- Nothing is **BREAKING**. With `AGENT_MODELS` unset, every conversation runs on `AGENT_MODEL` as before.

Out of scope:
- Choosing a model per message, or changing the default from the web app.
- Editing the list from the web app. It is configuration.
- Per-model budgets, limits or tool sets.
- Checking at start that a model string names a model the provider serves.

## Capabilities

### Modified Capabilities

- `chat`: a conversation can choose its model from a configured list.

## Impact

- Code: a `conversations.model` column and migration 0014, the model list and its validation, two API routes, the worker's choice of model for a turn, and a picker in the web app.
- Configuration: `AGENT_MODELS`, set from the chart's `agent.models`. Keys named by `api_key_env` come from the `dash-agent` Secret.
- API: `GET /api/models`, `PUT /api/conversations/{id}/model`, and `model` on every conversation response.
- Security: a choice with a `base_url` sends the conversation, memories included, to that endpoint. The list is operator configuration, so only the operator can add one.
