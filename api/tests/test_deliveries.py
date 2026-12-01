"""T604: the sandbox courier plans each order's arrival, the courier job
delivers what is due as order_delivered, and a customer follows their own
orders: preparing, on the way, delivered."""

import os
import statistics
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fitcore.sim_orders import LATENESS_MEAN, LATENESS_SPREAD, PROMISE_LOW
from flask import Flask
from flask.testing import FlaskClient
from test_access import PROJECT, bearer, customer, guest
from test_orders import KRUA, ORDER, ORDERS, _app, home, memory

from cfi_api.access import ACCESS, EMULATOR
from cfi_api.deliveries import (
    COURIERS,
    DELIVERED,
    ON_THE_WAY,
    PREPARING,
    deliver_due,
    order_delivered,
    plan,
    tracking,
)
from cfi_api.rules_service import create_rules_app
from cfi_api.runtime import load_model
from cfi_api.store import MemoryStore

T0 = datetime(2026, 12, 2, 2, 0, tzinfo=UTC)
MINE = "/api/v1/profiles/cust-1/deliveries"


@pytest.fixture
def app(reference_model: str) -> Flask:
    return _app(MODEL_PATH=reference_model, MODEL_VERSION="t112-sim")


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


def placed(app: Flask, client: FlaskClient, order: dict[str, Any] = ORDER) -> datetime:
    """Place order; when it was placed."""
    answer = client.post(ORDERS, json=order)
    assert answer.status_code == 201
    return datetime.fromisoformat(answer.get_json()["placed_at"])


def due(app: Flask, order_id: str) -> datetime:
    delivery = memory(app).find_delivery(order_id)
    assert delivery is not None and delivery["due_at"] is not None
    due_at: datetime = delivery["due_at"]
    return due_at


# --- The plan ---


def test_a_plan_is_the_promise_give_or_take_and_the_same_every_time() -> None:
    promise = timedelta(minutes=30)
    late = []
    for n in range(2000):
        courier, arrives = plan(f"ord-{n}", T0, promise)
        assert (courier, arrives) == plan(f"ord-{n}", T0, promise)
        assert courier.startswith("courier-sandbox-")
        assert 0 <= int(courier.removeprefix("courier-sandbox-")) < COURIERS
        assert arrives - T0 >= timedelta(minutes=PROMISE_LOW)
        late.append((arrives - T0 - promise).total_seconds() / 60)
    # As the simulator's deliveries: about 2 minutes late, 4 either way.
    assert statistics.mean(late) == pytest.approx(LATENESS_MEAN, abs=0.3)
    assert statistics.stdev(late) == pytest.approx(LATENESS_SPREAD, abs=0.3)
    # A short promise is never kept sooner than PROMISE_LOW minutes.
    for n in range(200):
        _, arrives = plan(f"quick-{n}", T0, timedelta(minutes=5))
        assert arrives - T0 >= timedelta(minutes=PROMISE_LOW)


def test_tracking_is_preparing_then_on_the_way_then_delivered() -> None:
    receipt = {
        "order_id": "ord-1",
        "restaurant_name": "Krua Khun Mae",
        "placed_at": T0,
        "promised_eta": T0 + timedelta(minutes=30),
    }
    delivery = {"due_at": T0 + timedelta(minutes=34), "delivered_at": None}
    at = [
        tracking(receipt, delivery, T0 + timedelta(minutes=m)) for m in (0, 16, 17, 40)
    ]
    assert [each["status"] for each in at] == [
        PREPARING,
        PREPARING,
        ON_THE_WAY,
        ON_THE_WAY,
    ]
    assert at[0] == {
        "order_id": "ord-1",
        "restaurant_name": "Krua Khun Mae",
        "status": PREPARING,
        "placed_at": T0,
        "promised_eta": T0 + timedelta(minutes=30),
        "eta": T0 + timedelta(minutes=34),
    }
    arrived = {"due_at": None, "delivered_at": T0 + timedelta(minutes=33)}
    done = tracking(receipt, arrived, T0 + timedelta(minutes=34))
    assert (done["status"], done["eta"]) == (DELIVERED, T0 + timedelta(minutes=33))


# --- The courier job ---


def test_the_courier_delivers_what_is_due_at_its_planned_time(
    app: Flask, client: FlaskClient
) -> None:
    placed_at = placed(app, client)
    due_at = due(app, "ord-1")
    db = memory(app)
    with app.app_context():
        assert deliver_due(db, due_at - timedelta(seconds=1)) == 0
        assert deliver_due(db, due_at + timedelta(minutes=1)) == 1
        assert deliver_due(db, due_at + timedelta(minutes=2)) == 0
    # The promised time and the actual one, both on the scored order.
    order = db.find_order("ord-1")
    assert order is not None
    assert order.promised_eta == placed_at + timedelta(minutes=30)
    assert order.delivered_at == due_at
    delivery = db.find_delivery("ord-1")
    assert delivery is not None
    assert (delivery["due_at"], delivery["delivered_at"]) == (None, due_at)
    assert order.courier_id == delivery["courier_id"]
    event = order_delivered(delivery, due_at)
    assert db.find_event(event["event_id"]) is not None


def test_a_delivery_that_cannot_be_scored_yet_stays_due(
    reference_model: str, caplog: pytest.LogCaptureFixture
) -> None:
    app = _app(MODEL_PATH=reference_model, MODEL_VERSION="t112-sim")
    client = app.test_client()
    placed(app, client)
    due_at = due(app, "ord-1")
    app.extensions["cfi_model"] = None  # the model is gone for now
    with app.app_context():
        assert deliver_due(memory(app), due_at + timedelta(minutes=1)) == 0
    assert "A delivery waits" in caplog.text
    assert due(app, "ord-1") == due_at
    app.extensions["cfi_model"] = load_model(reference_model, "t112-sim")
    with app.app_context():
        assert deliver_due(memory(app), due_at + timedelta(minutes=1)) == 1


def test_a_delivery_refused_for_good_is_delivered_and_logged(
    reference_model: str, caplog: pytest.LogCaptureFixture
) -> None:
    # Placed with no model, so its order_placed was never scored: there is no
    # order for order_delivered to fit. The courier still arrives.
    app = _app()
    client = app.test_client()
    placed(app, client)
    due_at = due(app, "ord-1")
    app.extensions["cfi_model"] = load_model(reference_model, "t112-sim")
    with app.app_context():
        assert deliver_due(memory(app), due_at + timedelta(minutes=1)) == 1
    assert "ord-1 was delivered, but its order_delivered was refused" in caplog.text
    delivery = memory(app).find_delivery("ord-1")
    assert delivery is not None and delivery["delivered_at"] == due_at


def test_the_rules_service_runs_the_courier_each_minute(
    app: Flask,
    client: FlaskClient,
    reference_model: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in [name for name in os.environ if name.startswith("CFI_")]:
        monkeypatch.delenv(name)
    rules = create_rules_app(
        {"MODEL_PATH": reference_model, "MODEL_VERSION": "t112-sim"}
    )
    # One Firestore for both services, as on Cloud Run.
    rules.extensions["cfi_store"] = memory(app)
    placed_at = placed(app, client)
    courier = rules.test_client()
    assert courier.post("/deliver").get_json() == {"delivered": 0}
    # Say the courier arrived the moment it was ordered: due now.
    delivery = memory(app).documents["deliveries/ord-1"]
    memory(app).documents["deliveries/ord-1"] = {**delivery, "due_at": placed_at}
    answer = courier.post("/deliver")
    assert (answer.status_code, answer.get_json()) == (200, {"delivered": 1})
    order = memory(app).find_order("ord-1")
    assert order is not None and order.delivered_at == placed_at
    assert courier.get("/deliver").status_code == 405


def test_without_a_model_the_rules_service_leaves_deliveries_due(
    app: Flask,
    client: FlaskClient,
    reference_model: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in [name for name in os.environ if name.startswith("CFI_")]:
        monkeypatch.delenv(name)
    rules = create_rules_app()
    rules.extensions["cfi_store"] = memory(app)
    placed_at = placed(app, client)
    delivery = memory(app).documents["deliveries/ord-1"]
    memory(app).documents["deliveries/ord-1"] = {**delivery, "due_at": placed_at}
    assert rules.test_client().post("/deliver").get_json() == {"delivered": 0}
    assert due(app, "ord-1") == placed_at
    with pytest.raises(ValueError, match="MODEL_PATH or REGISTRY"):
        create_rules_app(
            {"MODEL_PATH": reference_model, "MODEL_VERSION": "v", "REGISTRY": "memory"}
        )


# --- Following an order ---


def test_a_customer_follows_their_orders_until_delivered(
    app: Flask, client: FlaskClient
) -> None:
    assert client.get(MINE).get_json() == {"deliveries": []}
    placed_at = placed(app, client)
    due_at = due(app, "ord-1")
    listed = client.get(MINE).get_json()["deliveries"]
    assert listed == [
        {
            "order_id": "ord-1",
            "restaurant_name": "Krua Khun Mae",
            "status": PREPARING,
            "placed_at": placed_at.isoformat(),
            "promised_eta": (placed_at + timedelta(minutes=30)).isoformat(),
            "eta": due_at.isoformat(),
        }
    ]
    one = client.get(f"{MINE}/ord-1")
    assert (one.status_code, one.get_json()) == (200, listed[0])
    with app.app_context():
        deliver_due(memory(app), due_at)
    assert client.get(MINE).get_json() == {"deliveries": []}
    done = client.get(f"{MINE}/ord-1").get_json()
    assert (done["status"], done["eta"]) == (DELIVERED, due_at.isoformat())


def test_orders_are_listed_soonest_first(app: Flask, client: FlaskClient) -> None:
    memory(app).put_restaurant(
        {**KRUA, "restaurant_id": "rest-01", "delivery_minutes": 60}
    )
    placed(app, client, {**ORDER, "order_id": "slow", "restaurant_id": "rest-01"})
    placed(app, client, {**ORDER, "order_id": "quick"})
    listed = client.get(MINE).get_json()["deliveries"]
    assert [each["order_id"] for each in listed] == ["quick", "slow"]


def test_someone_elses_order_is_not_there(app: Flask, client: FlaskClient) -> None:
    placed(app, client)
    for path in [
        "/api/v1/profiles/cust-2/deliveries/ord-1",
        f"{MINE}/ord-9",
        f"{MINE}/__x__",
    ]:
        answer = client.get(path)
        assert answer.status_code == 404
        assert answer.get_json()["message"] == "There is no such order."
    assert client.get("/api/v1/profiles/cust-2/deliveries").get_json() == {
        "deliveries": []
    }


def test_an_order_paid_before_the_courier_is_not_followed(
    app: Flask, client: FlaskClient
) -> None:
    # Paid for before T604: its delivery has the address but no courier.
    placed(app, client)
    delivery = memory(app).documents["deliveries/ord-1"]
    memory(app).documents["deliveries/ord-1"] = {
        key: value
        for key, value in delivery.items()
        if key not in ("courier_id", "due_at", "delivered_at")
    }
    assert client.get(MINE).get_json() == {"deliveries": []}
    assert client.get(f"{MINE}/ord-1").status_code == 404
    with app.app_context():
        assert deliver_due(memory(app), datetime.now(UTC) + timedelta(days=1)) == 0


def test_a_customer_follows_their_own_orders_only(
    monkeypatch: pytest.MonkeyPatch, reference_model: str
) -> None:
    monkeypatch.setenv(EMULATOR, "127.0.0.1:9099")
    app = _app(
        MODEL_PATH=reference_model,
        MODEL_VERSION="t112-sim",
        AUTH="firebase",
        PROJECT=PROJECT,
    )
    client = app.test_client()
    mine = customer("cust-1")
    assert client.post(ORDERS, json=ORDER, headers=mine).status_code == 201
    for path in [MINE, f"{MINE}/ord-1"]:
        assert client.get(path).status_code == 401
        assert client.get(path, headers=mine).status_code == 200
        assert client.get(path, headers=bearer("admin")).status_code == 200
        for staff_or_guest in [guest(), bearer("viewer"), bearer("analyst")]:
            assert client.get(path, headers=staff_or_guest).status_code == 403
    theirs = "/api/v1/profiles/cust-2/deliveries"
    for path in [theirs, f"{theirs}/ord-1"]:
        refused = client.get(path, headers=mine)
        assert refused.status_code == 403
        assert (
            refused.get_json()["message"] == "A customer may act for themselves only."
        )


def test_following_is_documented() -> None:
    spec = _app().test_client().get("/api/v1/openapi.json").get_json()
    every = spec["paths"]["/api/v1/profiles/{customer_id}/deliveries"]["get"]
    one = spec["paths"]["/api/v1/profiles/{customer_id}/deliveries/{order_id}"]["get"]
    assert set(every["responses"]) == {"200", "401", "403", "default"}
    assert set(one["responses"]) == {"200", "401", "403", "404", "default"}
    assert every["security"] == ACCESS["deliveries.Deliveries", "GET"].security
    assert one["security"] == ACCESS["deliveries.Delivery", "GET"].security


def test_a_profile_is_needed_to_order_still(app: Flask, client: FlaskClient) -> None:
    # The courier needs somewhere to go: every order still needs an address.
    memory(app).delete_profile("cust-1")
    assert client.post(ORDERS, json=ORDER).status_code == 409
    memory(app).put_profile(home("cust-1"))
    assert client.post(ORDERS, json=ORDER).status_code == 201
    assert isinstance(memory(app), MemoryStore)
