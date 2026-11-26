import uuid
from typing import cast

import fakeredis
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from pydantic_ai.models.function import FunctionModel

from dash.agent import build_model
from dash.agent.tools import inbox_tools
from dash.config import Settings
from dash.db import Store
from dash.inbox.db import InboxStore
from dash.model_catalog import DEFAULT_MODEL, ModelCatalog, ModelChoice
from dash.modes import Mode
from dash.nango import Nango
from dash.queue import Job, Queue
from dash.web import create_app
from dash.worker import Worker
from tests.fakes import FakeEmbedder, FakeExtractor, FakeInboxStore, FakeStore, ScriptedModel

CATALOG = (
    '{"choices": ['
    '{"id": "mac", "label": "MacBook 27B", "base_url": "http://mac:1234/v1",'
    ' "model": "qwen/qwen3.8-27b", "api_key_env": "MAC_KEY"},'
    '{"id": "pc", "base_url": "http://llama:8080/v1", "model": "qwen3.5-9b"}'
    "]}"
)
BEDROCK_MODEL = "bedrock:zai.glm-5"


def test_the_catalog_lists_the_default_first_and_names_each_choice() -> None:
    assert ModelCatalog.parse(CATALOG).listing() == [
        {"id": DEFAULT_MODEL, "label": "Default"},
        {"id": "mac", "label": "MacBook 27B"},
        {"id": "pc", "label": "pc"},
    ]


def test_an_empty_setting_is_an_empty_catalog() -> None:
    assert ModelCatalog.parse("  ").choices == []


@pytest.mark.parametrize(
    "text",
    [
        '{"choices": [{"id": "a", "base_url": "u", "model": "m"},'
        ' {"id": "a", "base_url": "u", "model": "m"}]}',
        '{"choices": [{"id": "default", "base_url": "u", "model": "m"}]}',
        '{"choices": [{"id": "a", "model": "m", "api_key_env": "K"}]}',
        '{"choices": [{"id": "a", "base_url": "u", "model": "m", "apiKeyEnv": "K"}]}',
    ],
)
def test_a_bad_catalog_is_refused(text: str) -> None:
    with pytest.raises(ValidationError):
        ModelCatalog.parse(text)


def test_a_choice_reads_its_key_from_the_environment() -> None:
    choice = ModelChoice(api_key_env="K", base_url="u", id="a", model="m")

    assert choice.api_key({"K": "secret"}) == "secret"
    with pytest.raises(RuntimeError, match="K is not set"):
        choice.api_key({})


def test_a_choice_without_a_key_needs_none() -> None:
    assert ModelChoice(base_url="u", id="a", model="m").api_key({}) == ""


def test_a_choice_without_an_endpoint_is_a_pydantic_ai_model_name() -> None:
    choice = ModelChoice(id="glm", model=BEDROCK_MODEL)

    assert build_model(choice.model, choice.base_url, choice.api_key({})) == BEDROCK_MODEL


def test_the_catalog_setting_defaults_to_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://x/x")
    assert Settings.from_env().agent_models == ""

    monkeypatch.setenv("AGENT_MODELS", CATALOG)
    assert Settings.from_env().agent_models == CATALOG


@pytest.fixture
def client() -> TestClient:
    return TestClient(
        create_app(
            store=cast("Store", FakeStore()),
            queue=Queue(fakeredis.FakeAsyncRedis(decode_responses=True)),
            embedder=FakeEmbedder(),
            nango=Nango("http://nango.invalid", ""),
            models=ModelCatalog.parse(CATALOG),
        )
    )


def test_the_models_are_listed(client: TestClient) -> None:
    assert [m["id"] for m in client.get("/api/models").json()] == [DEFAULT_MODEL, "mac", "pc"]


def test_a_new_conversation_has_no_model(client: TestClient) -> None:
    created = client.post("/api/conversations").json()

    assert created["model"] is None
    assert client.get(f"/api/conversations/{created['id']}").json()["model"] is None


def test_the_model_can_be_changed_and_cleared(client: TestClient) -> None:
    url = f"/api/conversations/{client.post('/api/conversations').json()['id']}"

    assert client.put(f"{url}/model", json={"model": "mac"}).json()["model"] == "mac"
    assert client.get(url).json()["model"] == "mac"
    assert client.put(f"{url}/model", json={"model": DEFAULT_MODEL}).json()["model"] is None


def test_an_unknown_model_is_refused_and_changes_nothing(client: TestClient) -> None:
    url = f"/api/conversations/{client.post('/api/conversations').json()['id']}"
    client.put(f"{url}/model", json={"model": "mac"})

    refused = client.put(f"{url}/model", json={"model": "gone"})

    assert refused.status_code == 422
    assert client.get(url).json()["model"] == "mac"


def test_a_model_for_an_unknown_conversation_is_404(client: TestClient) -> None:
    assert (
        client.put(f"/api/conversations/{uuid.uuid4()}/model", json={"model": "mac"}).status_code
        == 404
    )


async def worker_with(*, default: ScriptedModel, local: ScriptedModel) -> tuple[Worker, FakeStore]:
    store, inbox = FakeStore(), FakeInboxStore()
    worker = Worker(
        store=cast("Store", store),
        inbox=cast("InboxStore", inbox),
        queue=Queue(fakeredis.FakeAsyncRedis(decode_responses=True)),
        agent=default.engine([inbox_tools(cast("InboxStore", inbox))]),
        embedder=FakeEmbedder(),
        extractor=FakeExtractor([]),
        top_k=8,
        models={"local": FunctionModel(stream_function=local.stream)},
    )
    return worker, store


async def ask(worker: Worker, store: FakeStore, model: str | None) -> None:
    conversation = await store.create_conversation()
    await store.set_conversation_model(conversation.id, model)
    await store.add_message(conversation.id, "user", "go")
    await worker.handle(Job("1-0", "j1", str(conversation.id)))


async def test_a_conversation_runs_on_the_model_it_chose() -> None:
    default, local = ScriptedModel(["from default"]), ScriptedModel(["from local"])
    worker, store = await worker_with(default=default, local=local)

    await ask(worker, store, "local")

    assert (len(default.requests), len(local.requests)) == (0, 1)


@pytest.mark.parametrize("stored", [None, "removed-from-config"])
async def test_a_conversation_without_a_usable_model_runs_on_the_default(
    stored: str | None,
) -> None:
    default, local = ScriptedModel(["from default"]), ScriptedModel(["from local"])
    worker, store = await worker_with(default=default, local=local)

    await ask(worker, store, stored)

    assert (len(default.requests), len(local.requests)) == (1, 0)


async def test_a_dream_runs_on_the_default_model() -> None:
    default, local = ScriptedModel(), ScriptedModel()
    worker, store = await worker_with(default=default, local=local)
    conversation = await store.create_conversation(mode=Mode.MANUAL)
    await store.set_conversation_model(conversation.id, "local")

    assert await worker.turn_model(conversation.id, dreaming=False) is not None
    assert await worker.turn_model(conversation.id, dreaming=True) is None
