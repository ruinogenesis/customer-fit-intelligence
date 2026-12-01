"""T602: the ordering app's catalog, GET /catalog, and the command that
writes it, python -m cfi_api.restaurants."""

import copy
import os
from datetime import UTC, datetime
from typing import Any

import pytest
from flask import Flask
from flask.testing import FlaskClient
from test_access import PROJECT, bearer, customer, guest

from cfi_api import create_app, restaurants
from cfi_api.access import ACCESS, EMULATOR
from cfi_api.store import MemoryStore

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
CATALOG = "/api/v1/catalog"


def _app(**config: Any) -> Flask:
    with pytest.MonkeyPatch.context() as env:
        for name in [name for name in os.environ if name.startswith("CFI_")]:
            env.delenv(name)
        return create_app(config)


def memory(app: Flask) -> MemoryStore:
    store = app.extensions["cfi_store"]
    assert isinstance(store, MemoryStore)
    return store


def test_the_catalog_lists_open_restaurants_by_name_with_their_menus() -> None:
    app = _app()
    client = app.test_client()
    assert client.get(CATALOG).get_json() == {
        "restaurants": [],
        "small_order": {"fee": 2000, "under": 10000},
    }
    written = restaurants.seed(memory(app), T0)
    closed = copy.deepcopy(written[3])
    closed["open"] = False
    memory(app).put_restaurant(closed)
    answer = client.get(CATALOG)
    assert answer.status_code == 200
    found = answer.get_json()["restaurants"]
    open_ = [r for r in written if r["restaurant_id"] != closed["restaurant_id"]]
    assert [r["restaurant_id"] for r in found] == [
        r["restaurant_id"]
        for r in sorted(open_, key=lambda r: (r["name"].casefold(), r["restaurant_id"]))
    ]
    first = next(r for r in written if r["restaurant_id"] == found[0]["restaurant_id"])
    assert found[0] == {
        key: value for key, value in first.items() if key not in ("open", "updated_at")
    }


def test_seeding_again_writes_the_same_catalog() -> None:
    store = MemoryStore()
    restaurants.seed(store, T0)
    before = store.list_restaurants()
    restaurants.seed(store, T0)
    assert store.list_restaurants() == before
    assert len(before) == 40


def test_anyone_signed_in_reads_the_catalog(
    monkeypatch: pytest.MonkeyPatch, reference_model: str
) -> None:
    monkeypatch.setenv(EMULATOR, "127.0.0.1:9099")
    app = _app(
        MODEL_PATH=reference_model,
        MODEL_VERSION="t112-sim",
        AUTH="firebase",
        PROJECT=PROJECT,
    )
    client: FlaskClient = app.test_client()
    unsigned = client.get(CATALOG)
    assert unsigned.status_code == 401
    assert unsigned.get_json()["message"] == "This request needs a sign-in token."
    for headers in [
        customer("cust-1"),
        bearer(),  # signed in, no role
        guest(),
        bearer("viewer"),
        bearer("admin"),
    ]:
        assert client.get(CATALOG, headers=headers).status_code == 200
    assert client.post(CATALOG, headers=customer("cust-1")).status_code == 405


def test_get_catalog_is_documented() -> None:
    spec = _app().test_client().get("/api/v1/openapi.json").get_json()
    get = spec["paths"]["/api/v1/catalog"]["get"]
    assert set(get["responses"]) == {"200", "401", "default"}
    assert get["security"] == ACCESS["catalog.Catalog", "GET"].security
    schema = spec["components"]["schemas"]
    listed = schema["Catalog"]["properties"]["restaurants"]["items"]["$ref"]
    restaurant = schema[listed.rsplit("/", 1)[1]]["properties"]
    assert "open" not in restaurant and "updated_at" not in restaurant
    assert {"restaurant_id", "name", "cuisine", "dishes"} <= set(restaurant)


def test_the_command_line_seeds_and_lists(capsys: pytest.CaptureFixture[str]) -> None:
    store = MemoryStore()
    assert restaurants.main(["list"], store=store) == 0
    assert capsys.readouterr().out == "No restaurants yet: run seed.\n"
    assert restaurants.main(["seed"], store=store) == 0
    dishes = sum(len(r["dishes"]) for r in store.list_restaurants())
    assert capsys.readouterr().out == f"Wrote 40 restaurants, with {dishes} dishes.\n"
    assert restaurants.main(["list"], store=store) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 40
    assert lines[0].split()[:3] == ["rest-30", "Baan", "Kra"]  # first by name
    assert lines[0].endswith("open")


def test_the_command_line_needs_a_project(capsys: pytest.CaptureFixture[str]) -> None:
    assert restaurants.main(["seed"]) == 2
    assert "Give --project" in capsys.readouterr().err
