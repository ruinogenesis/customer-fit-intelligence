"""T509: simulated customers respond to a rule's messages, worked out by
running their events through this API's own engine before they are sent."""

from collections.abc import Iterable
from datetime import UTC, datetime
from functools import cache
from typing import Any

import pytest
from fitcore.sim_events import simulate_events

from cfi_api import respond
from cfi_api.respond import (
    RESPONDING,
    NoAgreement,
    _agreed,
    customer_of,
    messaged_orders,
)

# In seed 9001's first 16 customers, Fad protection messages three in
# treatment: sim9001-000002, 000005 and 000015.
CUSTOMERS, SEED, DAYS = 16, 9001, 90.0
RULE = "fad-protection"


@cache
def responding(model: str) -> tuple[tuple[dict[str, Any], ...], dict[str, datetime]]:
    events, messaged = respond.respond(
        CUSTOMERS,
        SEED,
        DAYS,
        RULE,
        model_path=model,
        model_version="t112-sim",
        consent=True,
        report=lambda line: None,
    )
    return tuple(events), messaged


def by_customer(events: Iterable[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    found: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        found.setdefault(event["customer_id"], []).append(event)
    return found


def test_only_rules_that_decide_on_events_and_can_send_respond() -> None:
    assert RESPONDING == ("brand-to-lovemark", "fad-protection")


def test_the_orders_messaged_are_what_the_rule_decides_on_the_events_sent(
    reference_model: str,
) -> None:
    events, messaged = responding(reference_model)
    assert {customer_of(o) for o in messaged} == {
        f"sim{SEED}-{n:06d}" for n in (2, 5, 15)
    }
    # Sent to an API where only the rule acts, the same decisions come back.
    assert messaged_orders(events, RULE, reference_model, "t112-sim") == messaged


def test_the_engine_here_ignores_the_environment(
    reference_model: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # fake_orders runs with the write key exported, and maybe more (T205).
    for name, value in {
        "CFI_WRITE_KEY": "k3y",
        "CFI_AUTH": "firebase",
        "CFI_STORE": "firestore",
        "CFI_TOPIC": "raw-changes",
    }.items():
        monkeypatch.setenv(name, value)
    events, messaged = responding(reference_model)
    assert messaged_orders(events, RULE, reference_model, "t112-sim") == messaged


def number_of(event: dict[str, Any]) -> int:
    """The number of the order an event belongs to; 0 for none (consent)."""
    payload = event["payload"]
    order_id = payload.get("order_id") or payload.get("session_id", "")
    return int(order_id.removesuffix("-session").rsplit("-", 1)[1]) if order_id else 0


def test_only_messaged_customers_change_and_only_after_their_message(
    reference_model: str,
) -> None:
    events, messaged = responding(reference_model)
    plain = by_customer(simulate_events(CUSTOMERS, SEED, DAYS, consent=True))
    moved = by_customer(events)
    assert {c for c in plain if moved[c] != plain[c]} == {
        customer_of(o) for o in messaged
    }
    for customer in {customer_of(o) for o in messaged}:
        first = min(
            int(o.rsplit("-", 1)[1]) for o in messaged if o.startswith(customer)
        )
        assert [e for e in moved[customer] if number_of(e) <= first] == [
            e for e in plain[customer] if number_of(e) <= first
        ]


def test_decisions_are_settled_one_order_at_a_time() -> None:
    a1, a2, a3, a4 = (f"sim1-000001-{n:03d}" for n in (1, 2, 3, 4))
    b2, b5 = "sim1-000002-002", "sim1-000002-005"
    t, later = datetime(2026, 1, 9, tzinfo=UTC), datetime(2026, 1, 10, tzinfo=UTC)
    # Customer 1 agrees up to order 2; order 3 is newly decided, so it stands
    # and order 4, decided before order 3 was known, waits. Customer 2's
    # order 2 is no longer decided, so neither is anything after it.
    was = {a1: t, a2: t, b2: t, b5: t}
    now = {a1: t, a2: t, a3: t, a4: t, b5: t}
    assert _agreed(was, now) == {a1: t, a2: t, a3: t}
    assert _agreed({a1: t, a2: t}, {a1: t, a2: t}) == {a1: t, a2: t}
    assert _agreed({}, {a2: t, a4: t}) == {a2: t}
    # A message that now comes at another time differs too.
    assert _agreed({a1: t, a2: t}, {a1: later, a2: t}) == {a1: later}


def test_a_rule_that_cannot_message_anyone_is_refused(reference_model: str) -> None:
    with pytest.raises(ValueError, match="can't message anyone"):
        respond.respond(
            2,
            SEED,
            7.0,
            "fee-sensitivity",
            model_path=reference_model,
            model_version="x",
        )


def test_decisions_that_never_settle_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    sent = {"sim9001-000000-001": datetime(2026, 1, 2, tzinfo=UTC)}
    flips = iter([sent, {}] * respond.MAX_PASSES)
    monkeypatch.setattr(respond, "messaged_orders", lambda *args: next(flips))
    with pytest.raises(NoAgreement, match="did not settle"):
        respond.respond(
            1,
            SEED,
            7.0,
            RULE,
            model_path="",
            model_version="",
            report=lambda line: None,
        )
