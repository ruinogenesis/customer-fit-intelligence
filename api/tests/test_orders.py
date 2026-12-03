"""T603: POST /orders prices an order, takes payment in the sandbox, keeps
its receipt and a 30-day copy of its delivery address, and scores its
order_placed; and what it costs (cfi_api.pricing)."""

import copy
import json
import logging
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from flask import Flask
from flask.testing import FlaskClient
from test_access import PROJECT, bearer, customer, guest

from cfi_api import create_app, pricing
from cfi_api.access import ACCESS, EMULATOR
from cfi_api.deliveries import plan
from cfi_api.orders import DELIVERY_RETENTION, order_placed
from cfi_api.payments import (
    DECLINED_CARD,
    SANDBOX_CARD,
    Charge,
    Refund,
    SandboxPayments,
)
from cfi_api.runtime import load_model
from cfi_api.store import MemoryStore

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
ORDERS = "/api/v1/orders"
INDEXES = Path(__file__).parents[2] / "firestore.indexes.json"

KRUA: dict[str, Any] = {
    "restaurant_id": "rest-00",
    "name": "Krua Khun Mae",
    "cuisine": "Thai street food",
    "delivery_fee": 1500,
    "delivery_minutes": 30,
    "open": True,
    "dishes": [
        {
            "dish_id": "rest-00-01",
            "name": "Pad thai with shrimp",
            "description": "Rice noodles with egg, tofu and peanuts",
            "price": 8000,
        },
        {
            "dish_id": "rest-00-02",
            "name": "Mango sticky rice",
            "description": "With coconut cream",
            "price": 6000,
        },
    ],
    "updated_at": T0,
}

# One pad thai: ฿80 of food, under ฿100, so both fees: ฿80 + ฿15 + ฿20.
ORDER: dict[str, Any] = {
    "order_id": "ord-1",
    "customer_id": "cust-1",
    "restaurant_id": "rest-00",
    "lines": [{"dish_id": "rest-00-01", "quantity": 1}],
    "card": SANDBOX_CARD,
    "total": 11500,
}


class Recorder(SandboxPayments):
    """The sandbox, noting every charge and refund it is asked for."""

    def __init__(self) -> None:
        self.charges: list[tuple[int, str, str]] = []
        self.refunds: list[tuple[str, int, str]] = []

    def charge(self, amount: int, card: str, reference: str) -> Charge:
        self.charges.append((amount, card, reference))
        return super().charge(amount, card, reference)

    def refund(self, charge_id: str, amount: int, reference: str) -> Refund:
        self.refunds.append((charge_id, amount, reference))
        return super().refund(charge_id, amount, reference)


def _app(**config: Any) -> Flask:
    with pytest.MonkeyPatch.context() as env:
        for name in [name for name in os.environ if name.startswith("CFI_")]:
            env.delenv(name)
        app = create_app(config)
    app.extensions["cfi_payments"] = Recorder()
    store = memory(app)
    store.put_restaurant(KRUA)
    for customer_id in ("cust-1", "cust-2"):
        store.put_profile(home(customer_id))
    return app


def home(customer_id: str) -> dict[str, Any]:
    """A delivery address in the profile, which every order needs (T614)."""
    return {
        "customer_id": customer_id,
        "address": "99/1 Soi Sukhumvit 31, Bangkok 10110",
        "courier_note": "Leave it at the guard house",
        "updated_at": T0,
    }


@pytest.fixture
def app(reference_model: str) -> Flask:
    return _app(MODEL_PATH=reference_model, MODEL_VERSION="t112-sim")


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


def memory(app: Flask) -> MemoryStore:
    store = app.extensions["cfi_store"]
    assert isinstance(store, MemoryStore)
    return store


def charges(app: Flask) -> list[tuple[int, str, str]]:
    recorder = app.extensions["cfi_payments"]
    assert isinstance(recorder, Recorder)
    return recorder.charges


# --- What an order costs ---


def test_the_small_order_fee_comes_under_100_baht() -> None:
    assert pricing.small_order_fee(0) == 2000
    assert pricing.small_order_fee(9999) == 2000
    assert pricing.small_order_fee(10000) == 0
    assert pricing.small_order_fee(25000) == 0


def test_a_bill_takes_names_and_prices_from_the_menu() -> None:
    wanted = [
        {"dish_id": "rest-00-02", "quantity": 2},
        {"dish_id": "rest-00-01", "quantity": 1},
    ]
    bill = pricing.bill(KRUA, wanted)
    assert bill.lines == [
        {
            "dish_id": "rest-00-02",
            "name": "Mango sticky rice",
            "price": 6000,
            "quantity": 2,
        },
        {
            "dish_id": "rest-00-01",
            "name": "Pad thai with shrimp",
            "price": 8000,
            "quantity": 1,
        },
    ]
    assert (bill.food, bill.delivery_fee, bill.small_order_fee) == (20000, 1500, 0)
    assert bill.total == 21500
    with pytest.raises(pricing.NotOnTheMenu):
        pricing.bill(KRUA, [{"dish_id": "rest-01-01", "quantity": 1}])


# --- POST /orders ---


def test_an_order_is_priced_paid_kept_and_scored(
    app: Flask, client: FlaskClient
) -> None:
    before = datetime.now(UTC).replace(microsecond=0)
    answer = client.post(ORDERS, json=ORDER)
    assert answer.status_code == 201
    receipt = answer.get_json()
    placed_at = datetime.fromisoformat(receipt.pop("placed_at"))
    promised_eta = datetime.fromisoformat(receipt.pop("promised_eta"))
    assert before <= placed_at <= datetime.now(UTC)
    assert promised_eta == placed_at + timedelta(minutes=30)
    charge_id = receipt.pop("charge_id")
    assert charge_id.startswith("sandbox_")
    assert receipt == {
        "order_id": "ord-1",
        "customer_id": "cust-1",
        "restaurant_id": "rest-00",
        "restaurant_name": "Krua Khun Mae",
        "lines": [
            {
                "dish_id": "rest-00-01",
                "name": "Pad thai with shrimp",
                "price": 8000,
                "quantity": 1,
            }
        ],
        "food": 8000,
        "delivery_fee": 1500,
        "small_order_fee": 2000,
        "total": 11500,
        "gateway": "sandbox",
    }
    assert charges(app) == [(11500, SANDBOX_CARD, "ord-1")]
    kept = memory(app).find_receipt("ord-1")
    assert kept is not None and kept["charge_id"] == charge_id
    # Its order_placed was scored like any other: basket and both fees.
    order = memory(app).find_order("ord-1")
    assert order is not None
    assert (order.customer_id, order.restaurant_id) == ("cust-1", "rest-00")
    assert (order.basket_value, order.fees) == (8000, 3500)
    assert order.promised_eta == promised_eta
    assert memory(app).find_customer("cust-1") is not None
    event = order_placed(kept)
    assert memory(app).find_event(event["event_id"]) is not None


def test_an_order_keeps_a_copy_of_its_address_for_30_days(
    app: Flask, client: FlaskClient
) -> None:
    answer = client.post(ORDERS, json=ORDER)
    assert answer.status_code == 201
    placed_at = datetime.fromisoformat(answer.get_json()["placed_at"])
    delivery = memory(app).documents["deliveries/ord-1"]
    courier_id, due_at = plan("ord-1", placed_at, timedelta(minutes=30))
    assert delivery == {
        "order_id": "ord-1",
        "customer_id": "cust-1",
        "address": "99/1 Soi Sukhumvit 31, Bangkok 10110",
        "courier_note": "Leave it at the guard house",
        "expires_at": placed_at + DELIVERY_RETENTION,
        # The sandbox courier's run (T604), planned on the restaurant's time.
        "courier_id": courier_id,
        "due_at": due_at,
        "delivered_at": None,
    }
    assert DELIVERY_RETENTION == timedelta(days=30)
    # The receipt keeps no address; a later change to the profile leaves the
    # copy as it was.
    assert "address" not in memory(app).documents["receipts/ord-1"]
    memory(app).delete_profile("cust-1")
    assert memory(app).documents["deliveries/ord-1"] == delivery
    # Sent again after that, the order is still answered from its receipt.
    assert client.post(ORDERS, json=ORDER).status_code == 200


def test_an_order_needs_a_delivery_address_and_charges_nothing_without_one(
    app: Flask, client: FlaskClient
) -> None:
    memory(app).delete_profile("cust-1")
    answer = client.post(ORDERS, json=ORDER)
    assert answer.status_code == 409
    assert answer.get_json()["message"] == (
        "Add a delivery address in your profile first."
    )
    assert charges(app) == []
    assert memory(app).find_receipt("ord-1") is None
    assert "deliveries/ord-1" not in memory(app).documents


def test_the_ttl_policy_is_on_a_deliverys_expiry_and_two_fields_are_indexed(
    app: Flask, client: FlaskClient
) -> None:
    assert client.post(ORDERS, json=ORDER).status_code == 201
    fields = set(memory(app).documents["deliveries/ord-1"])
    overrides = [
        override
        for override in json.loads(INDEXES.read_text())["fieldOverrides"]
        if override["collectionGroup"] == "deliveries"
    ]
    # Every field a delivery holds has a decision. Only what the reads need
    # is indexed (T604): a customer's deliveries, and the courier's due ones.
    assert sorted(o["fieldPath"] for o in overrides) == sorted(fields)
    indexed = {o["fieldPath"]: o["indexes"] for o in overrides if o["indexes"]}
    ascending = [{"order": "ASCENDING", "queryScope": "COLLECTION"}]
    assert indexed == {"customer_id": ascending, "due_at": ascending}
    assert [o["fieldPath"] for o in overrides if o.get("ttl")] == ["expires_at"]


def test_sending_an_order_again_returns_its_receipt_and_charges_once(
    app: Flask, client: FlaskClient, caplog: pytest.LogCaptureFixture
) -> None:
    first = client.post(ORDERS, json=ORDER)
    again = client.post(ORDERS, json=ORDER)
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.get_json() == first.get_json()
    assert len(charges(app)) == 1
    # Its order_placed is the same event both times: a repeat, not a conflict.
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_an_order_id_used_for_another_order_is_refused(
    app: Flask, client: FlaskClient
) -> None:
    assert client.post(ORDERS, json=ORDER).status_code == 201
    for other in [
        {**ORDER, "customer_id": "cust-2"},
        {**ORDER, "lines": [{"dish_id": "rest-00-01", "quantity": 2}], "total": 17500},
    ]:
        answer = client.post(ORDERS, json=other)
        assert answer.status_code == 409
        assert answer.get_json()["message"] == (
            "This order_id was used for a different order."
        )
    assert len(charges(app)) == 1


def test_a_total_the_app_did_not_show_is_refused_and_nothing_is_charged(
    app: Flask, client: FlaskClient
) -> None:
    # Say the delivery fee went up after the app read the catalog.
    memory(app).put_restaurant({**KRUA, "delivery_fee": 2500})
    answer = client.post(ORDERS, json=ORDER)
    assert answer.status_code == 409
    assert answer.get_json() == {
        "code": "conflict",
        "message": "The total has changed to ฿125. Check your cart and pay again.",
    }
    assert charges(app) == []
    assert memory(app).find_receipt("ord-1") is None
    assert client.post(ORDERS, json={**ORDER, "total": 12500}).status_code == 201


def test_a_declined_card_charges_nothing_and_keeps_nothing(
    app: Flask, client: FlaskClient
) -> None:
    answer = client.post(ORDERS, json={**ORDER, "card": DECLINED_CARD})
    assert answer.status_code == 402
    assert answer.get_json() == {
        "code": "payment_required",
        "message": "The card was declined, so nothing was charged.",
    }
    assert memory(app).find_receipt("ord-1") is None
    assert memory(app).find_order("ord-1") is None
    # The customer may try again with the same checkout.
    assert client.post(ORDERS, json=ORDER).status_code == 201


def test_a_closed_restaurant_or_a_dish_not_on_the_menu_is_refused(
    app: Flask, client: FlaskClient
) -> None:
    closed = copy.deepcopy(KRUA)
    closed["open"] = False
    memory(app).put_restaurant(closed)
    for order, message in [
        (ORDER, "This restaurant isn't taking orders right now."),
        (
            {**ORDER, "restaurant_id": "rest-99"},
            "This restaurant isn't taking orders right now.",
        ),
    ]:
        answer = client.post(ORDERS, json=order)
        assert answer.status_code == 409
        assert answer.get_json()["message"] == message
    memory(app).put_restaurant(KRUA)
    gone = {**ORDER, "lines": [{"dish_id": "rest-00-09", "quantity": 1}]}
    answer = client.post(ORDERS, json=gone)
    assert answer.status_code == 409
    assert answer.get_json()["message"] == (
        "Something in your cart is no longer on the menu."
    )
    assert charges(app) == []


@pytest.mark.parametrize(
    "change",
    [
        {"lines": []},
        {"lines": [{"dish_id": "rest-00-01", "quantity": 0}]},
        {"lines": [{"dish_id": "rest-00-01", "quantity": 21}]},
        {"lines": [{"dish_id": "rest-00-01", "quantity": 1.0}]},
        {"lines": [ORDER["lines"][0], ORDER["lines"][0]]},
        {"card": "4242424242424242"},
        {"total": -1},
        {"order_id": "a/b"},
        {"tip": 500},
    ],
)
def test_a_request_that_is_not_an_order_is_refused(
    app: Flask, client: FlaskClient, change: dict[str, Any]
) -> None:
    answer = client.post(ORDERS, json={**ORDER, **change})
    assert answer.status_code == 422
    assert charges(app) == []


def test_an_order_is_kept_even_when_it_cannot_be_scored(
    reference_model: str, caplog: pytest.LogCaptureFixture
) -> None:
    app = _app()  # no model: order_placed cannot be scored
    client = app.test_client()
    assert client.post(ORDERS, json=ORDER).status_code == 201
    assert memory(app).find_receipt("ord-1") is not None
    assert memory(app).find_order("ord-1") is None
    assert "ord-1 is paid for, but its order_placed was not recorded" in caplog.text
    # Sent again once there is a model, it is scored then, and charged once.
    app.extensions["cfi_model"] = load_model(reference_model, "t112-sim")
    assert client.post(ORDERS, json=ORDER).status_code == 200
    assert memory(app).find_order("ord-1") is not None
    assert len(charges(app)) == 1


def test_a_customer_orders_for_themselves_only(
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
    assert client.post(ORDERS, json=ORDER).status_code == 401
    mine = customer("cust-1")
    assert client.post(ORDERS, json=ORDER, headers=mine).status_code == 201
    someone_else = {**ORDER, "order_id": "ord-2", "customer_id": "cust-2"}
    refused = client.post(ORDERS, json=someone_else, headers=mine)
    assert refused.status_code == 403
    assert refused.get_json()["message"] == "A customer may act for themselves only."
    for staff_or_guest in [guest(), bearer("viewer"), bearer("analyst")]:
        answer = client.post(ORDERS, json=someone_else, headers=staff_or_guest)
        assert answer.status_code == 403
    assert (
        client.post(ORDERS, json=someone_else, headers=bearer("admin")).status_code
        == 201
    )


def test_post_orders_is_documented() -> None:
    spec = _app().test_client().get("/api/v1/openapi.json").get_json()
    post = spec["paths"]["/api/v1/orders"]["post"]
    assert set(post["responses"]) == {
        "200",
        "201",
        "401",
        "402",
        "403",
        "409",
        "422",
        "default",
    }
    assert post["security"] == ACCESS["orders.Orders", "POST"].security


# --- The sandbox ---


def test_the_sandbox_approves_its_card_and_declines_the_other() -> None:
    sandbox = SandboxPayments()
    paid = sandbox.charge(11500, SANDBOX_CARD, "ord-1")
    assert paid.approved
    assert sandbox.charge(11500, SANDBOX_CARD, "ord-1") == paid
    assert sandbox.charge(11500, SANDBOX_CARD, "ord-2").charge_id != paid.charge_id
    assert not sandbox.charge(11500, DECLINED_CARD, "ord-3").approved
    with pytest.raises(ValueError, match="more than nothing"):
        sandbox.charge(0, SANDBOX_CARD, "ord-4")
    with pytest.raises(ValueError, match="no card"):
        sandbox.charge(11500, "4242424242424242", "ord-5")
