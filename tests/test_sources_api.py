from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dash.db import DataSource
from dash.sources.api import create_router
from dash.sources.common import Source
from dash.sources.db import SourceStore, is_due
from tests.fakes import FakeSourceStore

NOW = datetime(2026, 10, 15, 12, tzinfo=UTC)


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(create_router(store=cast("SourceStore", FakeSourceStore())))
    return TestClient(app)


def test_add_pause_and_remove_a_web_source(client: TestClient) -> None:
    added = client.post(
        "/api/sources", json={"kind": "web", "target": "https://n/", "every_minutes": 15}
    ).json()
    assert added == {
        "id": 1,
        "kind": "web",
        "target": "https://n/",
        "every_minutes": 15,
        "enabled": True,
        "checked_at": None,
        "route": None,
        "key": None,
        "origin": "stored",
    }

    paused = client.patch("/api/sources/1", json={"enabled": False}).json()

    assert paused["enabled"] is False
    assert client.get("/api/sources").json() == [paused]
    assert client.delete("/api/sources/1").status_code == 204
    assert client.get("/api/sources").json() == []


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "rss", "target": "https://n/"},
        {"kind": "web", "target": "ftp://n/"},
        {"kind": "web", "target": "https://n/", "every_minutes": 1},
    ],
)
def test_rejects_bad_sources(client: TestClient, body: dict[str, object]) -> None:
    assert client.post("/api/sources", json=body).status_code == 422


def test_unknown_source_is_404(client: TestClient) -> None:
    assert client.patch("/api/sources/9", json={"enabled": True}).status_code == 404
    assert client.delete("/api/sources/9").status_code == 404


@pytest.mark.parametrize(
    ("enabled", "checked_at", "due"),
    [
        (True, None, True),
        (True, NOW - timedelta(minutes=60), True),
        (True, NOW - timedelta(minutes=59), False),
        (False, None, False),
    ],
)
def test_is_due(enabled: bool, checked_at: datetime | None, due: bool) -> None:
    row = DataSource(
        kind="web", target="https://n/", every_minutes=60, enabled=enabled, checked_at=checked_at
    )
    assert is_due(row, NOW) is due


def test_route_can_be_set_and_cleared(client: TestClient) -> None:
    added = client.post(
        "/api/sources", json={"kind": "web", "target": "https://n/", "route": "flag"}
    ).json()
    assert added["route"] == "flag"

    assert client.patch("/api/sources/1", json={"enabled": False}).json()["route"] == "flag"
    assert client.patch("/api/sources/1", json={"route": None}).json()["route"] is None


def test_unknown_route_is_rejected(client: TestClient) -> None:
    client.post("/api/sources", json={"kind": "web", "target": "https://n/"})

    assert client.patch("/api/sources/1", json={"route": "delete"}).status_code == 422
    assert client.patch("/api/sources/1", json={"route": "chat"}).status_code == 422
    assert client.get("/api/sources").json()[0]["route"] is None


FEED = Source("atom", "https://github.com/whatever/dash/releases.atom")
FEED_KEY = "config:atom:https://github.com/whatever/dash/releases.atom"


@pytest.fixture
def configured_store() -> FakeSourceStore:
    return FakeSourceStore()


@pytest.fixture
def configured(configured_store: FakeSourceStore) -> TestClient:
    app = FastAPI()
    app.include_router(
        create_router(store=cast("SourceStore", configured_store), configured=[FEED])
    )
    return TestClient(app)


def test_a_configured_source_is_listed_as_built_in(configured: TestClient) -> None:
    assert configured.get("/api/sources").json() == [
        {
            "id": None,
            "key": FEED_KEY,
            "kind": "atom",
            "target": FEED.target,
            "every_minutes": None,
            "enabled": True,
            "checked_at": None,
            "route": None,
            "origin": "config",
        }
    ]


def test_a_configured_source_says_when_it_last_produced_an_item(
    configured: TestClient, configured_store: FakeSourceStore
) -> None:
    configured_store.item_at[str(FEED)] = NOW

    checked_at = configured.get("/api/sources").json()[0]["checked_at"]

    assert datetime.fromisoformat(checked_at) == NOW


def test_stored_sources_come_first_with_integer_ids(configured: TestClient) -> None:
    configured.post("/api/sources", json={"kind": "web", "target": "https://n/"})

    listed = configured.get("/api/sources").json()

    assert [(s["id"], s["origin"]) for s in listed] == [(1, "stored"), (None, "config")]


def test_the_same_source_in_both_places_is_listed_once_as_stored(configured: TestClient) -> None:
    added = configured.post(
        "/api/sources", json={"kind": "atom", "target": FEED.target, "every_minutes": 30}
    )

    assert added.status_code == 201
    assert added.json()["origin"] == "stored"
    listed = configured.get("/api/sources").json()
    assert [(s["id"], s["origin"], s["every_minutes"]) for s in listed] == [(1, "stored", 30)]


def test_changes_to_a_configured_source_are_refused(
    configured: TestClient, configured_store: FakeSourceStore
) -> None:
    configured_store.item_at[str(FEED)] = NOW
    before = configured.get("/api/sources").json()

    patched = configured.patch(f"/api/sources/{FEED_KEY}", json={"enabled": False})
    deleted = configured.delete(f"/api/sources/{FEED_KEY}")

    assert (patched.status_code, deleted.status_code) == (409, 409)
    assert "set in config" in patched.json()["detail"]
    assert "set in config" in deleted.json()["detail"]
    assert configured.get("/api/sources").json() == before


def test_an_unknown_key_is_404(configured: TestClient) -> None:
    assert configured.patch("/api/sources/config:web:https://x/", json={}).status_code == 404
    assert configured.delete("/api/sources/nope").status_code == 404
