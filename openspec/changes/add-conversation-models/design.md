## Context

`AGENT_MODEL` is a Pydantic AI model string. The provider prefix picks the client, and the client finds its own credentials, so `bedrock:<id>` works with the AWS keys the worker has. `AGENT_BASE_URL` is the other path: when it is set, requests go to that OpenAI-compatible API and `AGENT_MODEL` is the name to ask it for. One function builds the model for both.

## Decisions

**A choice is built the way the default is.** The same function takes a choice's `model`, `base_url` and key. So a choice with no `base_url` is a model string, and a choice with one is a model at that API. There is one rule for what a model is, not one for the default and another for the list.
- Alternative: keep `base_url` required and reach other providers through their OpenAI-compatible endpoints. Bedrock's needs its own API key, a second long-lived credential for an account the worker can already call.
- Alternative: a `provider` field per choice. The model string already carries the provider.

**A key needs an endpoint.** `api_key_env` is the key for a `base_url`. A choice that names a key and no endpoint is refused when the list is read, since the key would be ignored and the operator would not find out.

**A missing key stops the worker at start.** A choice whose `api_key_env` is not in the environment is a deployment mistake, and failing at start shows it sooner than a failed turn does.

**The list is read at start, as JSON.** `AGENT_MODELS` is an object with a `choices` list. Unknown fields are refused, ids are unique, and `default` is reserved for the default model. A bad list stops the process.

**The conversation stores the id, or nothing.** `conversations.model` holds a choice's id and is null for the default. Storing the id, not the model string, lets the operator repoint an id without touching conversations.

**The default is the fallback, without an error.** A laptop or a home GPU can be removed from the list at any time. A conversation that named it then runs on the default, and the web app shows it as Default. The dream always runs on the default, since it runs with nobody watching.

**Setting a model checks the list.** `PUT /api/conversations/{id}/model` takes an id from the list or `default`, which clears it. Anything else is a 422 and changes nothing.

**The picker hides when there is nothing to pick.** With only the default, the thread looks as it did.

## Risks / Trade-offs

- **A model string is not checked at start.** A misspelt one fails when a conversation that picked it runs a turn, as a wrong `AGENT_MODEL` does. Checking would mean a request to every provider at start.
- **Models differ in what they support.** A choice may lack tool calling, thinking or web search. The turn fails or degrades the way that provider does. This change does not describe models' abilities.
- **An endpoint that is down is not a missing choice.** A conversation on a sleeping laptop fails its turn. It does not fall back, because the choice is still in the list.
