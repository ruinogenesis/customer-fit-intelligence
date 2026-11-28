"""Simulated customers who respond to a rule's messages (T509).

A simulated customer who gets a message about an order is less likely to
stop, and waits less from then on for their next order
(fitcore.sim_outcomes.message_effect).
Which orders a rule messages is up to the rules engine, so the events are
worked out before they are sent: run through this API and its engine, in
this process, with only that rule acting, as test. Each order the rule
messages a treatment customer about is simulated again with the customer
responding from the moment of the decision, which changes their later
orders and so maybe the rule's later decisions; that repeats until the two
agree. An API where only that rule
acts, as test or live, then makes the same decisions, and its uplift report
(cfi_api.experiments) has a planted effect to find.

Only a rule that decides on events and whose channel can send responds
(RESPONDING): in the app, at no cost, so the daily budget never comes into
it and each customer's decisions depend on their own events alone.
"""

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from fitcore.sim_events import simulate_events
from fitcore.sim_orders import START

from cfi_api import rules
from cfi_api.app import DEFAULTS, create_app
from cfi_api.engine import (
    LOGIC,
    ON_ISSUE,
    READY_CHANNELS,
    RULE_CHANNELS,
    TREATMENT,
    decide,
    decide_on_issue,
    moment,
)
from cfi_api.export import MemoryPublisher
from cfi_api.rules_service import order, scoring
from cfi_api.store import MemoryStore

RESPONDING = tuple(
    sorted(
        rule_id
        for rule_id in (*LOGIC, *ON_ISSUE)
        if RULE_CHANNELS.get(rule_id) in READY_CHANNELS
    )
)
TEST = "test"
MAX_PASSES = 20  # far more than a customer's messages in any run so far


class NoAgreement(RuntimeError):
    """The decisions and the responses did not settle within MAX_PASSES."""


def customer_of(order_id: str) -> str:
    return order_id.rsplit("-", 1)[0]


def _number(order_id: str) -> int:
    return int(order_id.rsplit("-", 1)[1])


def messaged_orders(
    events: Iterable[Mapping[str, Any]],
    rule_id: str,
    model_path: str,
    model_version: str,
) -> dict[str, datetime]:
    """The orders rule_id messages a treatment customer about, each with when,
    when events go through this API with only that rule acting, as test.

    A decision comes at its trigger_at, the time of the event it decided on,
    and is about the customer's latest order placed by then: the order they
    respond after. The API here is the defaults, whatever CFI_* says in the
    environment: in memory, with no sign-in and no export.
    """
    app = create_app(
        {**DEFAULTS, "MODEL_PATH": model_path, "MODEL_VERSION": model_version}
    )
    store = app.extensions["cfi_store"] = MemoryStore(outbox=True)
    publisher = app.extensions["cfi_publisher"] = MemoryPublisher()
    now = datetime.now(UTC)
    rules.seed(store, now)
    store.set_rule_status(rule_id, TEST, now)
    client = app.test_client()
    placed: dict[str, list[tuple[datetime, str]]] = {}
    read = 0
    for event in events:
        response = client.post("/api/v1/events", json=event)
        if response.status_code not in (200, 201):
            raise ValueError(f"{event['event_id']} got {response.status_code}")
        if event["type"] == "order_placed":
            placed.setdefault(event["customer_id"], []).append(
                (moment(event["occurred_at"]), event["payload"]["order_id"])
            )
        for message in publisher.sent[read:]:
            row = json.loads(message)
            if row["collection"] == "scores":
                decide(store, scoring(row), now)
            elif row["collection"] == "orders" and (found := order(row))["issues"]:
                decide_on_issue(store, found, now)
        read = len(publisher.sent)
    about: dict[str, datetime] = {}
    for action in store.list_actions(1_000_000):
        if action["arm"] != TREATMENT or action["dry_run"]:
            continue
        at = moment(action["trigger_at"])
        order_id = max(p for p in placed[action["customer_id"]] if p[0] <= at)[1]
        about[order_id] = min(at, about.get(order_id, at))
    return about


def _agreed(
    messaged: Mapping[str, datetime], decided: Mapping[str, datetime]
) -> dict[str, datetime]:
    """Each customer's decided orders up to the first order where the two
    differ. Orders before it are settled, so the decision on it stands; the
    ones after may change once the customer responds to it."""
    kept: dict[str, datetime] = {}
    for customer in {customer_of(o) for o in (*messaged, *decided)}:
        mine = {(o, at) for o, at in messaged.items() if customer_of(o) == customer}
        theirs = {(o, at) for o, at in decided.items() if customer_of(o) == customer}
        first = min(mine ^ theirs, key=lambda pair: _number(pair[0]), default=None)
        last = None if first is None else _number(first[0])
        kept |= {o: at for o, at in theirs if last is None or _number(o) <= last}
    return kept


def respond(
    customers: int,
    seed: int,
    days: float,
    rule_id: str,
    *,
    model_path: str,
    model_version: str,
    plant: bool = False,
    consent: bool = False,
    start: datetime = START,
    report: Callable[[str], None] = print,
) -> tuple[list[dict[str, Any]], dict[str, datetime]]:
    """The run's events with its customers responding to rule_id's messages,
    and the orders it messages them about, each with when.

    Each pass sends the events of the customers whose messages changed (at
    first, everyone) through messaged_orders. Raises ValueError for a rule
    not in RESPONDING, and NoAgreement if it does not settle.
    """
    if rule_id not in RESPONDING:
        raise ValueError(f"{rule_id} can't message anyone: not one of {RESPONDING}")
    messaged: dict[str, datetime] = {}
    decided: dict[str, datetime] = {}
    changed: set[str] | None = None  # None: every customer
    for number in range(1, MAX_PASSES + 1):
        events = simulate_events(
            customers,
            seed,
            days,
            plant=plant,
            consent=consent,
            messaged=messaged,
            start=start,
        )
        mine: Sequence[dict[str, Any]] = (
            events
            if changed is None
            else [e for e in events if e["customer_id"] in changed]
        )
        who = len({e["customer_id"] for e in mine})
        plural = "customer" if who == 1 else "customers"
        report(f"Pass {number}: {rule_id} on the events of {who} {plural}.")
        found = messaged_orders(mine, rule_id, model_path, model_version)
        if changed is not None:  # the others' decisions stand
            found |= {
                o: at for o, at in decided.items() if customer_of(o) not in changed
            }
        decided = found
        settled = _agreed(messaged, decided)
        changed = {customer_of(o) for o, _ in settled.items() ^ messaged.items()}
        messaged = settled
        if not changed:
            return events, messaged
    raise NoAgreement(f"{rule_id}'s decisions did not settle in {MAX_PASSES} passes")
