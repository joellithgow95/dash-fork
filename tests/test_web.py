import uuid
from pathlib import Path
from typing import cast

import fakeredis
import httpx
import pytest
from fastapi.testclient import TestClient

from dash.db import Store
from dash.nango import Nango
from dash.queue import Queue
from dash.web import create_app
from tests.fakes import FakeEmbedder, FakeStore


@pytest.fixture
def store() -> FakeStore:
    return FakeStore()


PAGE = "<!doctype html><title>dash</title>"


@pytest.fixture
def index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    page = tmp_path / "index.html"
    page.write_text(PAGE)
    monkeypatch.setattr("dash.web.INDEX", page)
    return page


@pytest.fixture
def client(store: FakeStore) -> TestClient:
    app = create_app(
        store=cast("Store", store),
        queue=Queue(fakeredis.FakeAsyncRedis(decode_responses=True)),
        embedder=FakeEmbedder(),
        nango=Nango("http://nango.invalid", ""),
    )
    return TestClient(app)


def test_health(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}


@pytest.mark.usefixtures("index")
@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/memories",
        "/memories/12",
        "/apps",
        "/data",
        "/live",
        "/inbox",
        "/timeline",
        "/sources",
        "/sources/3",
        "/threads",
        "/workflows",
        "/workflows/1",
        "/routines",
        "/routines/2",
        "/rules",
        "/rules/7",
        "/wiki",
        "/wiki/people",
        "/artifacts",
        "/artifacts/plan-1234",
        "/files",
        "/files/artifacts",
        f"/c/{uuid.uuid4()}",
    ],
)
def test_client_routes_serve_the_index(client: TestClient, path: str) -> None:
    response = client.get(path)

    assert response.text == PAGE
    assert response.headers["cache-control"] == "no-cache"


def test_a_missing_build_says_how_to_make_it(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("dash.web.INDEX", tmp_path / "missing.html")

    response = client.get("/")

    assert response.status_code == 503
    assert "npm run build" in response.text


def test_send_message_enqueues_job(client: TestClient, store: FakeStore) -> None:
    conv = client.post("/api/conversations").json()

    response = client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "hi"})

    assert response.status_code == 202
    assert response.json()["job_id"].isalnum()
    assert [m.content for m in store.msgs] == ["hi"]
    assert client.get("/api/queue").json()["waiting"] == 1


def test_send_to_unknown_conversation_is_404(client: TestClient) -> None:
    url = "/api/conversations/00000000-0000-0000-0000-000000000000/messages"
    assert client.post(url, json={"content": "hi"}).status_code == 404


def test_delete_conversation(client: TestClient, store: FakeStore) -> None:
    conv = client.post("/api/conversations").json()
    client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "hi"})

    assert client.delete(f"/api/conversations/{conv['id']}").status_code == 204
    assert client.get("/api/conversations").json() == []
    assert store.msgs == []
    assert client.delete(f"/api/conversations/{conv['id']}").status_code == 404


def test_memories_add_search_delete(client: TestClient) -> None:
    created = client.post("/api/memories", json={"content": "The user likes tea."}).json()

    hits = client.get("/api/memories", params={"q": "The user likes tea."}).json()
    assert hits[0]["content"] == "The user likes tea."
    assert hits[0]["distance"] == 0
    assert client.delete(f"/api/memories/{created['id']}").status_code == 204
    assert client.get("/api/memories").json() == []
    assert client.delete(f"/api/memories/{created['id']}").status_code == 404


def test_connections_need_nango(client: TestClient) -> None:
    assert client.get("/api/config").json()["nango"] is False
    assert client.get("/api/connections").status_code == 503


def test_bad_job_id_rejected(client: TestClient) -> None:
    assert client.get("/api/jobs/a:b/events").status_code == 400


def test_stop_marks_the_job(store: FakeStore) -> None:
    server = fakeredis.FakeServer()
    queue = Queue(fakeredis.FakeAsyncRedis(server=server, decode_responses=True))
    app = create_app(
        store=cast("Store", store),
        queue=queue,
        embedder=FakeEmbedder(),
        nango=Nango("http://nango.invalid", ""),
    )
    client = TestClient(app)

    assert client.post("/api/jobs/abc123/stop").status_code == 202
    assert fakeredis.FakeRedis(server=server).exists("dash:stop:abc123") == 1
    assert client.post("/api/jobs/not-ok!/stop").status_code == 400


def test_nango_errors_become_502(store: FakeStore) -> None:
    def deny(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "unauthorized"})

    nango = Nango("http://nango.invalid", "bad-key")
    nango._client = httpx.AsyncClient(
        base_url="http://nango.invalid", transport=httpx.MockTransport(deny)
    )
    app = create_app(
        store=cast("Store", store),
        queue=Queue(fakeredis.FakeAsyncRedis(decode_responses=True)),
        embedder=FakeEmbedder(),
        nango=nango,
    )
    client = TestClient(app)
    for method, path in [("GET", "/api/connections"), ("POST", "/api/connections/session")]:
        res = client.request(method, path)
        assert res.status_code == 502
        assert "401" in res.json()["detail"]


async def test_messages_include_saved_events(client: TestClient, store: FakeStore) -> None:
    conv = client.post("/api/conversations").json()
    events = [{"kind": "tool", "tool": "terminal"}, {"kind": "delta", "text": "ok"}]
    await store.add_message(uuid.UUID(conv["id"]), "assistant", "ok", events)

    got = client.get(f"/api/conversations/{conv['id']}/messages").json()

    assert got == [{"id": got[0]["id"], "role": "assistant", "content": "ok", "events": events}]


async def test_live_lists_timeline_newest_first(client: TestClient, store: FakeStore) -> None:
    assert client.get("/api/live").json() == []
    await store.add_timeline("j1", "chat", {"conversation_id": "c1"})
    await store.add_timeline("j2", "update", {"title": "News", "url": "https://n/"})
    live = client.get("/api/live").json()
    assert [(e["kind"], e["data"]) for e in live] == [
        ("update", {"title": "News", "url": "https://n/"}),
        ("chat", {"conversation_id": "c1"}),
    ]
    assert client.post("/api/live").status_code == 405
