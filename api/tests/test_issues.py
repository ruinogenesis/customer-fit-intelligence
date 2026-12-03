"""T606: a customer reports a problem with a delivered order, once, within a
day; the sandbox refunds it by what went wrong; order_issue brings Service
recovery; and how it was handled is answered once, as x8."""

import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from flask import Flask
from flask.testing import FlaskClient
from test_access import PROJECT, bearer, customer, guest
from test_deliveries import MINE, delivered, due, placed
from test_orders import ORDER, ORDERS, Recorder, _app, memory
from test_rules_service import envelope

from cfi_api import rules
from cfi_api.access import ACCESS, EMULATOR
from cfi_api.deliveries import deliver_due
from cfi_api.export import MemoryPublisher
from cfi_api.issues import case_answered, case_refunded, order_issue
from cfi_api.payments import SandboxPayments
from cfi_api.rules_service import create_rules_app
from cfi_api.runtime import load_model
from cfi_api.store import Busy

ISSUE = f"{MINE}/ord-1/issue"
ANSWER = f"{ISSUE}/satisfaction"

# Two pad thai (฿80 each) and a mango sticky rice (฿60): ฿220 of food, so no
# small-order fee; ฿15 delivery.
BIG = {
    **ORDER,
    "order_id": "ord-2",
    "lines": [
        {"dish_id": "rest-00-01", "quantity": 2},
        {"dish_id": "rest-00-02", "quantity": 1},
    ],
    "total": 23500,
}
BIG_ISSUE = f"{MINE}/ord-2/issue"
PAD_THAI = {"dish_id": "rest-00-01", "name": "Pad thai with shrimp", "price": 8000}


@pytest.fixture
def app(reference_model: str) -> Flask:
    return _app(MODEL_PATH=reference_model, MODEL_VERSION="t112-sim")


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


def refunds(app: Flask) -> list[tuple[str, int, str]]:
    recorder = app.extensions["cfi_payments"]
    assert isinstance(recorder, Recorder)
    return recorder.refunds


def arrived(app: Flask, order_id: str, at: datetime) -> None:
    """Say order_id was delivered at at."""
    db = memory(app)
    path = f"deliveries/{order_id}"
    db.documents[path] = {**db.documents[path], "due_at": None, "delivered_at": at}


def charge_id(app: Flask, order_id: str) -> str:
    receipt = memory(app).find_receipt(order_id)
    assert receipt is not None
    found: str = receipt["charge_id"]
    return found


# --- What a report refunds ---


def test_missing_dishes_are_refunded_in_full_once(
    app: Flask, client: FlaskClient
) -> None:
    placed(app, client, BIG)
    with app.app_context():
        assert deliver_due(memory(app), due(app, "ord-2")) == 1
    report = {
        "issue_type": "missing",
        "dishes": [{"dish_id": "rest-00-01", "quantity": 1}],
    }
    answer = client.post(BIG_ISSUE, json=report)
    assert answer.status_code == 201
    body = answer.get_json()
    reported_at = datetime.fromisoformat(body.pop("reported_at"))
    assert body == {
        "order_id": "ord-2",
        "issue_type": "missing",
        "dishes": [{**PAD_THAI, "quantity": 1}],
        "refund": 8000,
    }
    assert abs(datetime.now(UTC) - reported_at) < timedelta(minutes=1)
    assert refunds(app) == [(charge_id(app, "ord-2"), 8000, "ord-2")]
    # Kept, with the sandbox's refund id.
    kept = memory(app).find_issue_report("ord-2")
    assert kept is not None
    assert kept["refund"] == 8000
    assert kept["refund_id"].startswith("sandbox_refund_")
    # order_issue on the order, and the case with its refund.
    db = memory(app)
    order = db.find_order("ord-2")
    assert order is not None
    assert [issue.issue_type for issue in order.issues] == ["missing"]
    case = db.find_event(case_refunded(kept)["event_id"])
    assert case is not None
    assert case.event["payload"]["refund_amount"] == 8000
    assert "satisfaction" not in case.event["payload"]
    # Its tracking says so.
    assert client.get(f"{MINE}/ord-2").get_json()["reported"] is True
    # The same report again: the first answer, refunded once. Another: refused.
    again = client.post(BIG_ISSUE, json=report)
    assert (again.status_code, again.get_json()) == (200, answer.get_json())
    assert len(refunds(app)) == 1
    other = client.post(BIG_ISSUE, json={"issue_type": "cold"})
    assert other.status_code == 409
    assert other.get_json()["message"] == "This order has been reported already."
    assert len(refunds(app)) == 1


def test_a_dish_with_no_quantity_is_all_of_it(app: Flask, client: FlaskClient) -> None:
    placed(app, client, BIG)
    arrived(app, "ord-2", datetime.now(UTC))
    report = {"issue_type": "wrong", "dishes": [{"dish_id": "rest-00-01"}]}
    answer = client.post(BIG_ISSUE, json=report)
    assert answer.status_code == 201
    assert answer.get_json()["dishes"] == [{**PAD_THAI, "quantity": 2}]
    assert answer.get_json()["refund"] == 16000
    # Sent again with the quantity spelled out, it is the same report.
    spelled = {
        "issue_type": "wrong",
        "dishes": [{"dish_id": "rest-00-01", "quantity": 2}],
    }
    assert client.post(BIG_ISSUE, json=spelled).status_code == 200
    one = {"issue_type": "wrong", "dishes": [{"dish_id": "rest-00-01", "quantity": 1}]}
    assert client.post(BIG_ISSUE, json=one).status_code == 409


def test_cold_food_refunds_a_fifth_of_the_food(app: Flask, client: FlaskClient) -> None:
    delivered(app, client)
    answer = client.post(ISSUE, json={"issue_type": "cold"})
    assert answer.status_code == 201
    assert (answer.get_json()["refund"], answer.get_json()["dishes"]) == (1600, [])
    assert refunds(app) == [(charge_id(app, "ord-1"), 1600, "ord-1")]


def test_lateness_refunds_the_delivery_fee_only_when_late(
    app: Flask, client: FlaskClient
) -> None:
    placed(app, client)
    receipt = memory(app).find_receipt("ord-1")
    assert receipt is not None
    promised: datetime = receipt["promised_eta"]
    # 29 seconds after the promise, the app says on time: nothing to refund.
    arrived(app, "ord-1", promised + timedelta(seconds=29))
    on_time = client.post(ISSUE, json={"issue_type": "late"})
    assert on_time.status_code == 409
    assert on_time.get_json()["message"] == (
        "It arrived on time, so lateness refunds nothing."
    )
    assert memory(app).find_issue_report("ord-1") is None
    assert refunds(app) == []
    # 30 seconds after, the app says a minute late: the delivery fee back.
    arrived(app, "ord-1", promised + timedelta(seconds=30))
    late = client.post(ISSUE, json={"issue_type": "late"})
    assert late.status_code == 201
    assert late.get_json()["refund"] == 1500


def test_nothing_to_refund_is_reported_all_the_same(
    app: Flask, client: FlaskClient
) -> None:
    memory(app).put_restaurant(
        {**memory(app).find_restaurant("rest-00"), "delivery_fee": 0}  # type: ignore[dict-item]
    )
    placed(app, client, {**ORDER, "total": 10000})
    receipt = memory(app).find_receipt("ord-1")
    assert receipt is not None and receipt["delivery_fee"] == 0
    arrived(app, "ord-1", receipt["promised_eta"] + timedelta(minutes=5))
    answer = client.post(ISSUE, json={"issue_type": "late"})
    assert (answer.status_code, answer.get_json()["refund"]) == (201, 0)
    assert refunds(app) == []
    kept = memory(app).find_issue_report("ord-1")
    assert kept is not None and kept["refund_id"] is None


# --- What may be reported ---


def test_an_order_is_reported_once_delivered_and_within_a_day(
    app: Flask, client: FlaskClient
) -> None:
    placed(app, client)
    early = client.post(ISSUE, json={"issue_type": "cold"})
    assert early.status_code == 409
    assert early.get_json()["message"] == "This order has not been delivered yet."
    arrived(app, "ord-1", datetime.now(UTC) - timedelta(hours=25))
    stale = client.post(ISSUE, json={"issue_type": "cold"})
    assert stale.status_code == 409
    assert stale.get_json()["message"] == (
        "It is over 24 hours since this order was delivered."
    )
    arrived(app, "ord-1", datetime.now(UTC) - timedelta(hours=23))
    assert client.post(ISSUE, json={"issue_type": "cold"}).status_code == 201


def test_a_report_names_dishes_for_missing_or_wrong_items_only(
    app: Flask, client: FlaskClient
) -> None:
    placed(app, client, BIG)
    arrived(app, "ord-2", datetime.now(UTC))
    pad_thai = {"dish_id": "rest-00-01"}
    for wrong in [
        {},
        {"issue_type": "burnt"},
        {"issue_type": "missing"},
        {"issue_type": "missing", "dishes": []},
        {"issue_type": "cold", "dishes": [pad_thai]},
        {"issue_type": "late", "dishes": [pad_thai]},
        {"issue_type": "wrong", "dishes": [pad_thai, pad_thai]},
        {"issue_type": "wrong", "dishes": [{**pad_thai, "quantity": 0}]},
        {"issue_type": "wrong", "dishes": [{**pad_thai, "quantity": "1"}]},
        {"issue_type": "cold", "refund": 100000},
    ]:
        assert client.post(BIG_ISSUE, json=wrong).status_code == 422, wrong
    not_ordered = client.post(
        BIG_ISSUE, json={"issue_type": "missing", "dishes": [{"dish_id": "rest-00-09"}]}
    )
    assert not_ordered.status_code == 409
    assert not_ordered.get_json()["message"] == "rest-00-09 was not in this order."
    too_many = client.post(
        BIG_ISSUE,
        json={"issue_type": "missing", "dishes": [{**pad_thai, "quantity": 3}]},
    )
    assert too_many.status_code == 409
    assert too_many.get_json()["message"] == "The order had 2 of Pad thai with shrimp."
    assert memory(app).find_issue_report("ord-2") is None
    assert refunds(app) == []


def test_someone_elses_order_cannot_be_reported(
    app: Flask, client: FlaskClient
) -> None:
    delivered(app, client)
    for path in [
        "/api/v1/profiles/cust-2/deliveries/ord-1/issue",
        f"{MINE}/ord-9/issue",
        f"{MINE}/__x__/issue",
    ]:
        answer = client.post(path, json={"issue_type": "cold"})
        assert answer.status_code == 404
        assert answer.get_json()["message"] == "There is no such order."
    assert refunds(app) == []


def test_a_report_that_cannot_be_scored_yet_is_sent_again_and_refunded_once(
    app: Flask,
    client: FlaskClient,
    reference_model: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    delivered(app, client)
    app.extensions["cfi_model"] = None  # the model is gone for now
    assert client.post(ISSUE, json={"issue_type": "cold"}).status_code == 503
    app.extensions["cfi_model"] = load_model(reference_model, "t112-sim")

    def busy(*args: Any) -> None:
        raise Busy("too much contention")

    with monkeypatch.context() as patch:
        patch.setattr(memory(app), "handle", busy)
        answer = client.post(ISSUE, json={"issue_type": "cold"})
        assert answer.status_code == 503
        assert answer.headers["Retry-After"] == "1"
    kept = memory(app).find_issue_report("ord-1")
    assert kept is not None
    assert memory(app).find_event(order_issue(kept)["event_id"]) is None
    # Sent again: recorded now, and refunded only the first time.
    assert client.post(ISSUE, json={"issue_type": "cold"}).status_code == 200
    assert memory(app).find_event(order_issue(kept)["event_id"]) is not None
    assert len(refunds(app)) == 1


# --- Service recovery (the done-when) ---


def test_a_report_brings_service_recovery_in_dry_run(
    app: Flask, client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = memory(app)
    rules.seed(db, datetime.now(UTC))
    db.set_rule_status("service-recovery", "dry_run", datetime.now(UTC))
    delivered(app, client)
    # From here on, every saved change goes to Pub/Sub, as on dev.
    db.has_outbox = True
    publisher = app.extensions["cfi_publisher"] = MemoryPublisher()
    assert client.post(ISSUE, json={"issue_type": "cold"}).status_code == 201
    for name in [name for name in os.environ if name.startswith("CFI_")]:
        monkeypatch.delenv(name)
    rules_app = create_rules_app()
    rules_app.extensions["cfi_store"] = db
    pushed = rules_app.test_client()
    for message in publisher.sent:
        assert (
            pushed.post("/push", json=envelope(json.loads(message))).status_code == 204
        )
    recovered = [a for a in db.list_actions(10) if a["rule_id"] == "service-recovery"]
    assert [(a["action_id"], a["dry_run"], a["channel"]) for a in recovered] == [
        ("service-recovery--ord-1", True, "voucher")
    ]


# --- How it was handled ---


def test_how_it_was_handled_is_answered_once(app: Flask, client: FlaskClient) -> None:
    delivered(app, client)
    assert client.post(ANSWER, json={"satisfaction": 4}).status_code == 404
    assert client.post(ISSUE, json={"issue_type": "cold"}).status_code == 201
    answer = client.post(ANSWER, json={"satisfaction": 4})
    assert answer.status_code == 201
    assert answer.get_json() == {"order_id": "ord-1", "satisfaction": 4}
    kept = memory(app).find_issue_report("ord-1")
    assert kept is not None
    event_id = case_answered(kept, 4, datetime.now(UTC))["event_id"]
    record = memory(app).find_event(event_id)
    assert record is not None
    assert record.event["payload"]["satisfaction"] == 4
    assert record.event["payload"]["refund_amount"] == 1600
    # Scored: the customer now expects about 4 from recovery handling (x8).
    found = memory(app).find_customer("cust-1")
    assert found is not None
    assert found.baselines["x8"].weight > 0
    again = client.post(ANSWER, json={"satisfaction": 4})
    assert (again.status_code, again.get_json()) == (200, answer.get_json())
    other = client.post(ANSWER, json={"satisfaction": 2})
    assert other.status_code == 409
    assert other.get_json()["message"] == "This report has been answered already."
    for wrong in [{}, {"satisfaction": 0}, {"satisfaction": 6}, {"satisfaction": "4"}]:
        assert client.post(ANSWER, json=wrong).status_code == 422, wrong


def test_someone_elses_report_cannot_be_answered(
    app: Flask, client: FlaskClient
) -> None:
    delivered(app, client)
    assert client.post(ISSUE, json={"issue_type": "cold"}).status_code == 201
    for path in [
        "/api/v1/profiles/cust-2/deliveries/ord-1/issue/satisfaction",
        f"{MINE}/ord-9/issue/satisfaction",
    ]:
        answer = client.post(path, json={"satisfaction": 5})
        assert answer.status_code == 404
        assert answer.get_json()["message"] == "This order has no report."


# --- The sandbox ---


def test_the_sandbox_refunds_once_per_reference() -> None:
    sandbox = SandboxPayments()
    first = sandbox.refund("sandbox_1", 1600, "ord-1")
    assert first == sandbox.refund("sandbox_1", 1600, "ord-1")
    assert first != sandbox.refund("sandbox_1", 1600, "ord-2")
    assert first.refund_id.startswith("sandbox_refund_")
    with pytest.raises(ValueError, match="more than nothing"):
        sandbox.refund("sandbox_1", 0, "ord-1")


# --- Who may ---


def test_a_customer_reports_their_own_orders_only(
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
    with app.app_context():
        assert deliver_due(memory(app), due(app, "ord-1")) == 1
    cold = {"issue_type": "cold"}
    for path, body in [(ISSUE, cold), (ANSWER, {"satisfaction": 5})]:
        assert client.post(path, json=body).status_code == 401
        for staff_or_guest in [guest(), bearer("viewer"), bearer("analyst")]:
            assert (
                client.post(path, json=body, headers=staff_or_guest).status_code == 403
            )
        assert client.post(path, json=body, headers=mine).status_code == 201
        assert client.post(path, json=body, headers=bearer("admin")).status_code == 200
        theirs = path.replace("cust-1", "cust-2")
        refused = client.post(theirs, json=body, headers=mine)
        assert refused.status_code == 403
        assert (
            refused.get_json()["message"] == "A customer may act for themselves only."
        )


def test_reporting_is_documented() -> None:
    spec = _app().test_client().get("/api/v1/openapi.json").get_json()
    base = "/api/v1/profiles/{customer_id}/deliveries/{order_id}/issue"
    report = spec["paths"][base]["post"]
    answer = spec["paths"][f"{base}/satisfaction"]["post"]
    assert set(report["responses"]) == {
        "200",
        "201",
        "401",
        "403",
        "404",
        "409",
        "422",
        "503",
        "default",
    }
    assert set(answer["responses"]) == set(report["responses"])
    assert report["security"] == ACCESS["issues.Issue", "POST"].security
    assert answer["security"] == ACCESS["issues.Satisfaction", "POST"].security
