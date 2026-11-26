## 1. Model list

- [x] 1.1 Read `AGENT_MODELS` into a list of choices and refuse a repeated id, the id `default` and unknown fields. Verify: tests for each refusal and for an empty setting.
- [x] 1.2 Let a choice leave out `base_url` and be a Pydantic AI model string, and refuse a key with no endpoint. Verify: a test that such a choice builds to its model string, and one for the refusal.
- [x] 1.3 Set `AGENT_MODELS` from the chart's `agent.models`. Verify: `helm template` with one choice of each kind.

## 2. Storage and API

- [x] 2.1 Add `conversations.model` with migration 0014 and return `model` wherever a conversation is returned. Verify: a new conversation has no model.
- [x] 2.2 Add `GET /api/models` and `PUT /api/conversations/{id}/model`. Verify: tests for set, clear, a 422 on an unknown model that changes nothing, and a 404 on an unknown conversation.

## 3. Worker

- [x] 3.1 Run a turn on the conversation's model, and on the default when it has none or names one that is gone. Verify: a test for each.
- [x] 3.2 Run the dream on the default. Verify: a test with a conversation that chose a model.

## 4. Web app

- [x] 4.1 Add the picker beside the mode in a thread, hidden when only the default exists, showing Default for a model that is gone. Verify: unit tests for the choices and the label.

## 5. Checks

- [x] 5.1 Ruff, pyright and the tests pass, and `openspec validate --all --strict` passes.
