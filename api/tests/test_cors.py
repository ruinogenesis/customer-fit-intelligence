"""T601: the ordering app's web build calls the API from another origin."""

import pytest
from fitcore.sim_events import simulate_events
from flask.testing import FlaskClient

from cfi_api import create_app

APP = "http://localhost:5050"
EVENTS = "/api/v1/events"
EVENT = simulate_events(1, seed=1, days=7.0)[0]


def client(reference_model: str, origins: object) -> FlaskClient:
    config = {
        "MODEL_PATH": reference_model,
        "MODEL_VERSION": "t112-sim",
        "APP_ORIGINS": origins,
    }
    return create_app(config).test_client()


def test_an_allowed_origin_may_call_and_ask_first(reference_model: str) -> None:
    api = client(reference_model, f"{APP} https://app.example.com")
    preflight = api.options(
        EVENTS,
        headers={
            "Origin": APP,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization, content-type",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["Access-Control-Allow-Origin"] == APP
    assert preflight.headers["Access-Control-Allow-Methods"] == "GET, POST"
    assert preflight.headers["Access-Control-Allow-Headers"] == (
        "Authorization, Content-Type"
    )
    assert preflight.headers["Access-Control-Max-Age"] == "3600"
    posted = api.post(EVENTS, json=EVENT, headers={"Origin": APP})
    assert posted.status_code == 201
    assert posted.headers["Access-Control-Allow-Origin"] == APP
    assert "Access-Control-Allow-Methods" not in posted.headers
    assert "Origin" in posted.headers["Vary"]


@pytest.mark.parametrize("origins", [None, APP])
def test_another_origin_gets_no_permission(
    reference_model: str, origins: object
) -> None:
    api = client(reference_model, origins)
    for answer in [
        api.options(EVENTS, headers={"Origin": "https://elsewhere.example"}),
        api.get("/api/v1/health", headers={"Origin": "https://elsewhere.example"}),
        api.get("/api/v1/health"),
    ]:
        assert "Access-Control-Allow-Origin" not in answer.headers


@pytest.mark.parametrize(
    ("origins", "error"),
    [
        (5050, TypeError),
        ("localhost:5050", ValueError),
        ("http://localhost:5050/", ValueError),
        ("ftp://example.com", ValueError),
        ("https://", ValueError),
    ],
)
def test_a_setting_that_is_not_origins_stops_the_app(
    reference_model: str, origins: object, error: type[Exception]
) -> None:
    with pytest.raises(error):
        client(reference_model, origins)
