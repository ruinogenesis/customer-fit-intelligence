"""T614: a customer keeps one delivery address, for themselves only, and it
stays out of everything but profiles/{customer_id}."""

import os
from datetime import UTC, datetime
from typing import Any

import pytest
from flask import Flask
from flask.testing import FlaskClient
from test_access import PROJECT, bearer, customer, guest

from cfi_api import create_app
from cfi_api.access import ACCESS, EMULATOR
from cfi_api.store import MemoryStore

ADDRESS = "/api/v1/profiles/cust-1/address"
HOME = {
    "address": "99/1 Soi Sukhumvit 31, Khlong Toei Nuea, Watthana, Bangkok 10110",
    "courier_note": "Leave it at the guard house",
}


def _app(**config: Any) -> Flask:
    with pytest.MonkeyPatch.context() as env:
        for name in [name for name in os.environ if name.startswith("CFI_")]:
            env.delenv(name)
        return create_app(config)


@pytest.fixture
def app() -> Flask:
    return _app()


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


def memory(app: Flask) -> MemoryStore:
    store = app.extensions["cfi_store"]
    assert isinstance(store, MemoryStore)
    return store


def test_a_customer_saves_reads_changes_and_deletes_their_address(
    client: FlaskClient,
) -> None:
    missing = client.get(ADDRESS)
    assert missing.status_code == 404
    assert missing.get_json()["message"] == "No delivery address is saved."
    before = datetime.now(UTC)
    typed = {
        "address": "  99/1 Soi Sukhumvit 31\nBangkok 10110\n\n",
        "courier_note": " Leave it at the guard house ",
    }
    saved = client.put(ADDRESS, json=typed)
    assert saved.status_code == 200
    profile = saved.get_json()
    updated_at = datetime.fromisoformat(profile.pop("updated_at"))
    assert before <= updated_at <= datetime.now(UTC)
    assert profile == {
        "customer_id": "cust-1",
        "address": "99/1 Soi Sukhumvit 31\nBangkok 10110",
        "courier_note": "Leave it at the guard house",
    }
    assert client.get(ADDRESS).get_json() == saved.get_json()
    # Saved again, it replaces the one before; the note may be left out.
    moved = client.put(ADDRESS, json={"address": "1 Silom Road, Bangkok 10500"})
    assert moved.get_json()["courier_note"] == ""
    assert client.get(ADDRESS).get_json()["address"] == "1 Silom Road, Bangkok 10500"
    assert client.delete(ADDRESS).status_code == 204
    assert client.get(ADDRESS).status_code == 404
    assert client.delete(ADDRESS).status_code == 204


def test_an_address_stays_out_of_everything_but_the_profile(
    app: Flask, client: FlaskClient
) -> None:
    assert client.put(ADDRESS, json=HOME).status_code == 200
    assert set(memory(app).documents) == {"profiles/cust-1"}


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"address": ""},
        {"address": " \n "},
        {"address": "x" * 301},
        {"address": 5},
        {"address": "1 Silom Road", "courier_note": "x" * 201},
        {"address": "1 Silom Road", "phone": "0812345678"},
    ],
)
def test_an_address_that_is_empty_too_long_or_more_is_refused(
    app: Flask, client: FlaskClient, body: dict[str, Any]
) -> None:
    assert client.put(ADDRESS, json=body).status_code == 422
    assert memory(app).documents == {}


def test_a_customer_id_that_cannot_be_one_finds_nothing(client: FlaskClient) -> None:
    for path in ["/api/v1/profiles/../address", "/api/v1/profiles/__x__/address"]:
        assert client.put(path, json=HOME).status_code == 404


def test_a_customer_reaches_their_own_address_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(EMULATOR, "127.0.0.1:9099")
    client = _app(AUTH="firebase", PROJECT=PROJECT).test_client()
    for method in (client.get, client.put, client.delete):
        assert method(ADDRESS, json=HOME).status_code == 401
    mine = customer("cust-1")
    assert client.put(ADDRESS, json=HOME, headers=mine).status_code == 200
    assert client.get(ADDRESS, headers=mine).status_code == 200
    theirs = "/api/v1/profiles/cust-2/address"
    for method in (client.get, client.put, client.delete):
        refused = method(theirs, json=HOME, headers=mine)
        assert refused.status_code == 403
        assert refused.get_json()["message"] == (
            "A customer may act for themselves only."
        )
    # A body naming them does not open someone else's path.
    sneaky = {**HOME, "customer_id": "cust-1"}
    assert client.put(theirs, json=sneaky, headers=mine).status_code == 403
    for staff_or_guest in [guest(), bearer("viewer"), bearer("analyst")]:
        assert client.get(ADDRESS, headers=staff_or_guest).status_code == 403
    assert client.get(ADDRESS, headers=bearer("admin")).status_code == 200
    assert client.delete(ADDRESS, headers=mine).status_code == 204


def test_the_address_is_documented() -> None:
    spec = _app().test_client().get("/api/v1/openapi.json").get_json()
    path = spec["paths"]["/api/v1/profiles/{customer_id}/address"]
    assert set(path["get"]["responses"]) == {"200", "401", "403", "404", "default"}
    assert set(path["put"]["responses"]) == {"200", "401", "403", "422", "default"}
    assert set(path["delete"]["responses"]) == {"204", "401", "403", "default"}
    for method in ("get", "put", "delete"):
        rule = ACCESS["profiles.Address", method.upper()]
        assert path[method]["security"] == rule.security
