## ADDED Requirements

### Requirement: The operator configures the models a conversation can pick

The system SHALL read a list of model choices from `AGENT_MODELS`, a JSON object with a `choices` list. Each choice SHALL have an `id` and a `model`, and MAY have a `label`, a `base_url` and an `api_key_env`. An unset or empty `AGENT_MODELS` SHALL be an empty list.

#### Scenario: No list

- **WHEN** `AGENT_MODELS` is not set
- **THEN** every conversation runs on `AGENT_MODEL`

### Requirement: A choice is a model string or a model at an OpenAI-compatible API

A choice without a `base_url` SHALL be a Pydantic AI model string, used as `AGENT_MODEL` is. A choice with a `base_url` SHALL send its requests to that OpenAI-compatible API, naming the model `model`, with the key held in the environment variable `api_key_env` when one is named.

#### Scenario: A second model at the default's provider

- **WHEN** `AGENT_MODELS` holds a choice with `model` `bedrock:zai.glm-5` and no `base_url`
- **THEN** a conversation that picks it runs on that model with the credentials the default model uses

#### Scenario: A model at an OpenAI-compatible API

- **WHEN** `AGENT_MODELS` holds a choice with a `base_url`, a `model` and an `api_key_env`
- **THEN** a conversation that picks it sends its requests to that URL, naming that model, with the key from that variable

### Requirement: A bad model list is refused at start

The system SHALL refuse to start when `AGENT_MODELS` holds two choices with the same `id`, a choice with the `id` `default`, a choice with a field it does not know, or a choice that names an `api_key_env` without a `base_url`. The worker SHALL refuse to start when a choice names an `api_key_env` that is not set in its environment.

#### Scenario: A key with no endpoint

- **WHEN** a choice has an `api_key_env` and no `base_url`
- **THEN** the system does not start

#### Scenario: A repeated id

- **WHEN** two choices have the same `id`
- **THEN** the system does not start

#### Scenario: A key that is not set

- **WHEN** a choice names an `api_key_env` and the worker's environment does not hold it
- **THEN** the worker does not start

### Requirement: The models are listed

The system SHALL return the models a conversation can pick from `GET /api/models`, each with an `id` and a `label`. The first SHALL be the default, with the `id` `default` and the label `Default`. A choice without a `label` SHALL be listed with its `id` as the label.

#### Scenario: A list with two choices

- **WHEN** a client requests `GET /api/models` and two choices are configured
- **THEN** the response lists `default` and then the two choices in their configured order

### Requirement: A conversation chooses its model

The system SHALL store a `model` on every conversation, the `id` of a choice or null for the default, and return it wherever it returns a conversation. A new conversation SHALL have none. `PUT /api/conversations/{id}/model` SHALL set it to the `id` of a configured choice, and SHALL clear it when given `default`.

#### Scenario: Pick a model

- **WHEN** a client sets a conversation's model to the `id` of a configured choice
- **THEN** the response and later reads of the conversation show that `id`

#### Scenario: Go back to the default

- **WHEN** a client sets a conversation's model to `default`
- **THEN** the conversation's `model` is null

#### Scenario: A model that is not in the list

- **WHEN** a client sets a conversation's model to an `id` that is not configured
- **THEN** the response is 422 and the conversation's model is unchanged

#### Scenario: An unknown conversation

- **WHEN** a client sets the model of a conversation that does not exist
- **THEN** the response is 404

### Requirement: A turn runs on the conversation's model

The worker SHALL run a conversation's turn on the model the conversation chose. It SHALL run on the default model when the conversation chose none, or chose an `id` that is no longer configured. The dream SHALL run on the default model.

#### Scenario: A conversation that chose a model

- **WHEN** a turn runs for a conversation whose model is a configured choice
- **THEN** the model requests go to that choice and none go to the default

#### Scenario: A choice removed from configuration

- **WHEN** a turn runs for a conversation whose model is no longer configured
- **THEN** the turn runs on the default model

#### Scenario: The dream

- **WHEN** the dream runs
- **THEN** it runs on the default model

### Requirement: The web app lets a person pick the model

The web app SHALL show a model picker in a thread when at least one choice is configured besides the default, and SHALL not show it otherwise. It SHALL show a conversation whose model is no longer configured as running on the default.

#### Scenario: Only the default

- **WHEN** no choices are configured
- **THEN** the thread shows no model picker

#### Scenario: A stored model that is gone

- **WHEN** a conversation's model is no longer configured
- **THEN** the picker shows Default
