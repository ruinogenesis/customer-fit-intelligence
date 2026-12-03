"""Firestore documents v1: the shape of everything the system keeps (T301).

COLLECTIONS lists every collection, each with the schema its documents
must pass. check() validates one document before it is written: the API's
stores call it on every write, so a document of the wrong shape fails the
request instead of reaching Firestore. Reads are not checked.

The descriptions here are the documentation. fitcore/DOCUMENTS.md is made
from them (python -m fitcore.documents > fitcore/DOCUMENTS.md), and a test
fails if it is out of date.

Conventions, as for events (fitcore.schemas): ids are usable as document
ids; timestamps carry a timezone (Firestore keeps them in UTC); money is
whole satang. Scores are between 0 and 1.

Each later task adds its own fields here: consent on customers (T610); the
automation guardrails' settings and daily budgets (T502); the restaurants
and their menus the ordering app shows (T602); the receipts of the orders
it places (T603); each customer's delivery address (T614), and each
order's copy of it (T603).

customer_document and order_document (and their inverses) convert
fitcore.scoring's Customer and Order, for the API and for Cloud Functions.
"""

import inspect
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

from marshmallow import Schema, ValidationError, fields, validate, validates_schema

from fitcore.expectations import Baseline
from fitcore.features import INPUTS
from fitcore.model import LATENTS, QUADRANTS, SCORES
from fitcore.schemas import (
    ACTION_RESULTS,
    ARMS,
    CHANNELS,
    CONSENT_SOURCES,
    ISSUE_TYPES,
    RATINGS,
    EventSchema,
    StrictBoolean,
    StrictSchema,
    check_id,
)
from fitcore.scoring import (
    DRIVERS,
    PRIORS,
    Consent,
    Customer,
    Issue,
    Order,
    Scores,
)

ROLES: tuple[str, ...] = ("admin", "analyst", "viewer")
MODEL_STATUSES: tuple[str, ...] = ("candidate", "live", "retired")
RULE_KINDS: tuple[str, ...] = ("service", "marketing")
RULE_STATUSES: tuple[str, ...] = ("dry_run", "test", "live", "off")


# --- Fields ---


def _id(description: str, *, allow_none: bool = False) -> fields.String:
    return fields.String(
        required=True,
        allow_none=allow_none,
        validate=[validate.Length(min=1), check_id],
        metadata={"description": description},
    )


def _text(description: str) -> fields.String:
    return fields.String(
        required=True,
        validate=validate.Length(min=1),
        metadata={"description": description},
    )


def _choice(
    choices: tuple[str, ...], description: str, *, allow_none: bool = False
) -> fields.String:
    return fields.String(
        required=True,
        allow_none=allow_none,
        validate=validate.OneOf(choices),
        metadata={"description": description},
    )


def _time(description: str, *, allow_none: bool = False) -> fields.AwareDateTime:
    return fields.AwareDateTime(
        required=True, allow_none=allow_none, metadata={"description": description}
    )


def _satang(description: str) -> fields.Integer:
    return fields.Integer(
        required=True,
        strict=True,
        validate=validate.Range(min=0),
        metadata={"description": description},
    )


def _unit(description: str, *, allow_none: bool = False) -> fields.Float:
    return fields.Float(
        required=True,
        allow_none=allow_none,
        validate=validate.Range(min=0, max=1),
        metadata={"description": description},
    )


def _share(description: str) -> fields.Float:
    """A contribution to a score: between -1 and 1, as scores are 0 to 1."""
    return fields.Float(
        required=True,
        validate=validate.Range(min=-1, max=1),
        metadata={"description": description},
    )


def _distinct(names: list[str]) -> None:
    if len(set(names)) != len(names):
        raise ValidationError("Each input at most once.")


def _drivers(description: str, *, allow_none: bool = False) -> fields.List:
    return fields.List(
        fields.String(validate=validate.OneOf(INPUTS)),
        required=True,
        allow_none=allow_none,
        validate=[validate.Length(max=DRIVERS), _distinct],
        metadata={"description": description},
    )


def _flag(description: str) -> StrictBoolean:
    return StrictBoolean(required=True, metadata={"description": description})


def _map(description: str) -> fields.Dict:
    return fields.Dict(required=True, metadata={"description": description})


def _nested(schema: type[Schema], description: str, **kwargs: Any) -> fields.Nested:
    return fields.Nested(
        schema, required=True, metadata={"description": description}, **kwargs
    )


def _gs_path(description: str) -> fields.String:
    return fields.String(
        required=True,
        validate=validate.Regexp(r"^gs://[^/]+/.+"),
        metadata={"description": description},
    )


# --- Parts shared by several documents ---


class LatentsSchema(StrictSchema):
    """The five latents of one scoring (fitcore.model.LATENTS)."""

    respect = _unit("Respect")
    love = _unit("Love")
    convenience = _unit("Convenience value")
    trust = _unit("Trust")
    fit = _unit("Overall fit")


class ScoresSchema(LatentsSchema):
    """One order's scores, as POST /events answers them."""

    churn_risk = _unit("Chance of no order in the next 30 days")
    quadrant = _choice(QUADRANTS, "Love-matrix quadrant, from the model's lines (D5)")


class InputSharesSchema(StrictSchema):
    """Each input's contribution to one score (fitcore.model.attributions)."""

    x1 = _share("Speed vs promise")
    x2 = _share("App ease")
    x3 = _share("Fee load")
    x4 = _share("Order fidelity")
    x5 = _share("Courier conduct")
    x6 = _share("Food and selection")
    x7 = _share("Personalization and delight")
    x8 = _share("Recovery handling")


def _covers_every_score(value: Mapping[str, Any]) -> None:
    if set(value) != set(SCORES):
        raise ValidationError(f"Must cover exactly {', '.join(SCORES)}.")


class EventResultSchema(StrictSchema):
    """What POST /events answered for an event."""

    event_id = fields.UUID(
        required=True, metadata={"description": "The event's id, as text"}
    )
    customer_id = _id("The event's customer")
    duplicate = _flag("True if this event_id was already received")
    order_id = _id("The order this event re-scored; null if none", allow_none=True)
    scores = _nested(
        ScoresSchema, "That order's new scores; null if none changed", allow_none=True
    )
    drivers = _drivers(
        f"The inputs that moved that order's fit most, biggest first (at most "
        f"{DRIVERS}); null if no score changed",
        allow_none=True,
    )
    model_version = _text("The model that scored it")


class ConsentSchema(StrictSchema):
    marketing = StrictBoolean(
        required=True,
        metadata={"description": "True if given, false if withdrawn"},
    )
    at = _time("When the customer gave or withdrew it")
    source = _choice(CONSENT_SOURCES, "Where they did")


class ExpectationSchema(StrictSchema):
    """One input's expectation (fitcore.expectations.Baseline)."""

    mean = fields.Float(
        required=True,
        metadata={"description": "Exponentially weighted mean, in the input's units"},
    )
    weight = fields.Float(
        required=True,
        validate=validate.Range(min=0),
        metadata={"description": "Effective number of observations behind it"},
    )
    last_seen = _time(
        "When the last observation came in; null before the first", allow_none=True
    )


class IssueSchema(StrictSchema):
    """One order_issue on an order."""

    issue_type = _choice(ISSUE_TYPES, "What went wrong")
    at = _time("When it was reported")


def _covers_every_prior(value: Mapping[str, Any]) -> None:
    if set(value) != set(PRIORS):
        raise ValidationError(f"Must cover exactly {', '.join(PRIORS)}.")


# --- The nine collections ---


class EventDocument(StrictSchema):
    """events/{event_id}: an event as received, and what it got back."""

    event = _nested(
        EventSchema, "The event as received and validated (fitcore.schemas)"
    )
    result = _nested(EventResultSchema, "What POST /events answered")
    expires_at = _time(
        "When Firestore's TTL policy deletes it: 30 days after the API received "
        "it (T305); BigQuery keeps every event"
    )


class CustomerDocument(StrictSchema):
    """customers/{customer_id}: a customer's expectations and latest scores."""

    customer_id = _id("The customer")
    expectations = fields.Dict(
        required=True,
        keys=fields.String(validate=validate.OneOf(tuple(PRIORS))),
        values=fields.Nested(ExpectationSchema),
        validate=_covers_every_prior,
        metadata={
            "description": "Expectation per input, x2..x8 (x1 is judged against "
            "the promise)",
            "keys": "x2..x8",
        },
    )
    latest_order_id = _id(
        "The latest order placed; null before the first", allow_none=True
    )
    latest_placed_at = _time(
        "When it was placed; null before the first order", allow_none=True
    )
    scores = _nested(
        LatentsSchema,
        "The latest order's latents; null before the first scoring",
        allow_none=True,
    )
    churn_risk = _unit(
        "The latest order's churn risk; null before the first", allow_none=True
    )
    quadrant = _choice(
        QUADRANTS,
        "The latest order's quadrant; null before the first",
        allow_none=True,
    )
    model_version = _text("The model behind the scores")
    consent = _nested(
        ConsentSchema,
        "Their latest marketing consent (T610); null when never asked, which "
        "counts as no consent",
        allow_none=True,
    )

    @validates_schema
    def parts_go_together(self, data: dict[str, Any], **kwargs: Any) -> None:
        if (data["latest_order_id"] is None) != (data["latest_placed_at"] is None):
            raise ValidationError("latest_order_id and latest_placed_at go together.")
        scored = [data[name] is None for name in ("scores", "churn_risk", "quadrant")]
        if len(set(scored)) > 1:
            raise ValidationError("scores, churn_risk and quadrant go together.")


class ScoreEntryDocument(StrictSchema):
    """customers/{customer_id}/scores/{event_id}: one scoring of one order."""

    event_id = fields.UUID(
        required=True, metadata={"description": "The event that scored it, as text"}
    )
    order_id = _id("The order scored")
    at = _time("When that event occurred")
    scores = _nested(LatentsSchema, "The order's latents")
    churn_risk = _unit("The order's churn risk")
    quadrant = _choice(QUADRANTS, "The order's quadrant")
    contributions = fields.Dict(
        required=True,
        keys=fields.String(validate=validate.OneOf(SCORES)),
        values=fields.Nested(InputSharesSchema),
        validate=_covers_every_score,
        metadata={
            "description": "Each input's share of how far each score sits from an "
            "order exactly as expected (every gap 0); a score's eight add up to that "
            "distance (T115)",
            "keys": ", ".join(SCORES),
        },
    )
    drivers = _drivers(
        f"The inputs that moved fit most, up or down, biggest first (at most {DRIVERS})"
    )
    model_version = _text("The model that scored it")


class OrderDocument(StrictSchema):
    """orders/{order_id}: an order's record and its gaps so far."""

    order_id = _id("The order")
    customer_id = _id("Who placed it")
    restaurant_id = _id("Where from")
    placed_at = _time("When it was placed")
    promised_eta = _time("When it was promised")
    basket_value = _satang("Basket value, in satang")
    fees = _satang("Fees, in satang")
    promo_used = _flag("True if it used a promo")
    courier_id = _id("Who delivered it; null until delivered", allow_none=True)
    delivered_at = _time("When it was delivered; null until then", allow_none=True)
    issues = fields.List(
        fields.Nested(IssueSchema),
        required=True,
        metadata={"description": "Every order_issue, in the order received"},
    )
    ratings = fields.Dict(
        required=True,
        keys=fields.String(validate=validate.OneOf(RATINGS)),
        values=fields.Integer(strict=True, validate=validate.Range(min=1, max=5)),
        metadata={
            "description": "The latest rating of each kind, 1 to 5",
            "keys": ", ".join(RATINGS),
        },
    )
    gaps = fields.Dict(
        required=True,
        keys=fields.String(validate=validate.OneOf(INPUTS)),
        values=fields.Float(),
        metadata={
            "description": "The inputs this order has measured, in model units",
            "keys": "x1..x8",
        },
    )

    @validates_schema
    def delivery_goes_together(self, data: dict[str, Any], **kwargs: Any) -> None:
        if (data["courier_id"] is None) != (data["delivered_at"] is None):
            raise ValidationError("courier_id and delivered_at go together.")


class RuleDocument(StrictSchema):
    """rules/{rule_id}: an automation rule (T501 sets condition and action)."""

    rule_id = _id("The rule")
    name = _text("What staff call it")
    kind = _choice(
        RULE_KINDS, "service rules skip the marketing consent and frequency cap"
    )
    status = _choice(
        RULE_STATUSES, "dry_run logs only; test and live act; off is the kill switch"
    )
    holdout_share = _unit("Share of customers held out: 0.5 in test, 0.1 when live")
    condition = _map(
        "The numbers its logic fires on, over the logic's own defaults "
        "(cfi_api.engine, T501)"
    )
    action = _map(
        "What it sends: value, a voucher's or credit's worth in satang, over the "
        "logic's own default (T502)"
    )
    caps = _map(
        "Not used: the guardrails are the same for every rule "
        "(settings/automations, T502)"
    )
    updated_at = _time("When it last changed")


class ActionDocument(StrictSchema):
    """actions/{action_id}: one decision of one rule, holdouts included."""

    action_id = _id("The action")
    rule_id = _id("The rule that decided it")
    customer_id = _id("For whom")
    arm = _choice(ARMS, "treatment acts; holdout is only logged")
    channel = _choice(CHANNELS, "Where it goes")
    dry_run = _flag("True if the rule was in dry_run, so nothing was sent")
    decided_at = _time("When the rule decided")
    trigger_at = _time(
        "When what it decided on happened: the scored or reported event, or the "
        "sweep; uplift's 14 and 30 days count from here (T507)"
    )
    cost = _satang(
        "What it spends from the daily budget if sent: a voucher's or credit's "
        "worth; 0 for a message (T502)"
    )
    send_at = _time(
        "When it may go out: at once, or when quiet hours end for a marketing "
        "action (T502)"
    )
    outcome = _choice(
        ACTION_RESULTS,
        "The furthest it got: withheld when a check at send time stopped it "
        "(T504); null until known",
        allow_none=True,
    )
    dispatched_at = _time(
        "When it was sent or withheld; null until then, and always for a dry run "
        "or a holdout (T504)",
        allow_none=True,
    )


class InboxDocument(StrictSchema):
    """customers/{customer_id}/inbox/{action_id}: an in-app message (T504)."""

    action_id = _id("The action that sent it")
    rule_id = _id("The rule that decided it")
    message = _text("Which message: the app holds its words (cfi_api.engine)")
    sent_at = _time("When it was sent")
    read_at = _time("When the customer opened it; null until then", allow_none=True)


_CLOCK = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"


def _clock(description: str) -> fields.String:
    return fields.String(
        required=True,
        validate=validate.Regexp(_CLOCK, error="Not an HH:MM time of day."),
        metadata={"description": description},
    )


class FrequencyCapSchema(StrictSchema):
    actions = fields.Integer(
        required=True,
        strict=True,
        validate=validate.Range(min=1),
        metadata={"description": "At most this many marketing decisions per customer"},
    )
    days = fields.Integer(
        required=True,
        strict=True,
        validate=validate.Range(min=1),
        metadata={"description": "over the last this many days, both arms counted"},
    )


class QuietHoursSchema(StrictSchema):
    start = _clock("When they start, HH:MM local time")
    end = _clock("When they end, HH:MM; before start means the next morning")
    time_zone = fields.String(
        required=True,
        validate=validate.OneOf(["Asia/Bangkok"]),
        metadata={"description": "The customers' time zone (one market, D7)"},
    )


class AutomationSettingsDocument(StrictSchema):
    """settings/automations: the guardrails every rule shares (T502)."""

    enabled = _flag("False is the global kill switch: no rule decides anything")
    frequency_cap = _nested(FrequencyCapSchema, "Service rules are exempt")
    quiet_hours = _nested(
        QuietHoursSchema, "A marketing action decided then waits until they end"
    )
    daily_budget = _satang(
        "Vouchers and credits the treatment arm may spend per local day; once "
        "it is spent, no rule that spends decides again that day"
    )
    updated_at = _time("When it last changed")


class BudgetDocument(StrictSchema):
    """budget/{day}: what the rules spent on one local day (T502)."""

    day = fields.String(
        required=True,
        validate=validate.Regexp(r"^\d{4}-\d{2}-\d{2}$"),
        metadata={"description": "The local day, YYYY-MM-DD"},
    )
    spent = _satang("The treatment arm's vouchers and credits that day, so far")
    updated_at = _time("When it last changed")


class DishSchema(StrictSchema):
    dish_id = _id("The dish, unique across the catalog")
    name = _text("What the menu calls it")
    description = _text("A line about it, for the menu")
    price = _satang("What it costs")


def _distinct_dishes(dishes: list[Mapping[str, Any]]) -> None:
    ids = [dish["dish_id"] for dish in dishes]
    if len(set(ids)) != len(ids):
        raise ValidationError("Each dish_id may appear once.")


class RestaurantDocument(StrictSchema):
    """restaurants/{restaurant_id}: a restaurant and its menu (T602)."""

    restaurant_id = _id("The restaurant: the id its orders carry")
    name = _text("Its name, as customers see it")
    cuisine = _text("What it cooks, as customers browse it")
    delivery_fee = _satang("What delivery from it costs")
    delivery_minutes = fields.Integer(
        required=True,
        strict=True,
        validate=validate.Range(min=1, max=240),
        metadata={"description": "How long its orders usually take to arrive"},
    )
    open = _flag("Whether it takes orders: the catalog leaves out one that is not")
    dishes = fields.List(
        fields.Nested(DishSchema),
        required=True,
        validate=[validate.Length(min=1), _distinct_dishes],
        metadata={"description": "Its menu, in the order it lists them"},
    )
    updated_at = _time("When it last changed")


# Who took the money: only the sandbox for now (T603). A payment provider
# joins it once D1 and D2 settle who takes the money.
GATEWAYS: tuple[str, ...] = ("sandbox",)


class LineSchema(StrictSchema):
    dish_id = _id("The dish")
    name = _text("What the menu called it then")
    price = _satang("What one cost then")
    quantity = fields.Integer(
        required=True,
        strict=True,
        validate=validate.Range(min=1),
        metadata={"description": "How many"},
    )


class ReceiptDocument(StrictSchema):
    """receipts/{order_id}: what a customer bought and paid for (T603).

    Prices are as they were when the order was placed, so a later change to
    the menu leaves the receipt as it was.
    """

    order_id = _id("The order: its orders/{order_id} once order_placed is scored")
    customer_id = _id("Who bought it")
    restaurant_id = _id("Where from")
    restaurant_name = _text("The restaurant's name then")
    lines = fields.List(
        fields.Nested(LineSchema),
        required=True,
        validate=[validate.Length(min=1), _distinct_dishes],
        metadata={"description": "What was in the cart, in the order it was"},
    )
    food = _satang("What the dishes came to: each line's price times quantity")
    delivery_fee = _satang("The restaurant's delivery fee then")
    small_order_fee = _satang("The small-order fee: 0 unless the food came to little")
    total = _satang("What was charged: the food and both fees")
    gateway = _choice(GATEWAYS, "Who took the payment")
    charge_id = _id("The payment, as the gateway knows it")
    placed_at = _time("When it was paid for")
    promised_eta = _time("When it was promised to arrive")

    @validates_schema
    def sums_add_up(self, data: dict[str, Any], **kwargs: Any) -> None:
        food = sum(line["price"] * line["quantity"] for line in data["lines"])
        if data["food"] != food:
            raise ValidationError("food must be what the lines come to.")
        if data["total"] != food + data["delivery_fee"] + data["small_order_fee"]:
            raise ValidationError("total must be the food and both fees.")


# How long a delivery address and a note for the courier may be (T614).
LONGEST_ADDRESS = 300
LONGEST_NOTE = 200


class ProfileDocument(StrictSchema):
    """profiles/{customer_id}: where a customer of the ordering app wants
    orders delivered (T614).

    Kept for delivery alone, on the contract basis of the PDPA: it is not
    exported, scored or shown to staff screens, and apps cannot read it.
    """

    customer_id = _id("Whose: their Firebase user id")
    address = fields.String(
        required=True,
        validate=validate.Length(min=1, max=LONGEST_ADDRESS),
        metadata={"description": "Where to deliver, as the customer wrote it"},
    )
    courier_note = fields.String(
        required=True,
        validate=validate.Length(max=LONGEST_NOTE),
        metadata={
            "description": "For the courier, such as where to leave it; may be empty"
        },
    )
    updated_at = _time("When the customer last changed it")


class DeliveryDocument(StrictSchema):
    """deliveries/{order_id}: where an order went, copied from the profile
    when it was paid for (T603), and its sandbox courier's run (T604).

    Its own document, so Firestore's TTL policy deletes it 30 days on and
    the receipt stays; a later change to the profile leaves it as it was.
    Until the courier arrives, due_at says when it will; then due_at is null
    and delivered_at says when it did.
    """

    order_id = _id("The order: its receipts/{order_id}")
    customer_id = _id("Whose order")
    address = fields.String(
        required=True,
        validate=validate.Length(min=1, max=LONGEST_ADDRESS),
        metadata={"description": "Where it went, as the profile said then"},
    )
    courier_note = fields.String(
        required=True,
        validate=validate.Length(max=LONGEST_NOTE),
        metadata={"description": "The note for the courier then; may be empty"},
    )
    expires_at = _time(
        "When Firestore's TTL policy deletes it: 30 days after the order was paid for"
    )
    courier_id = _id("The sandbox courier taking it")
    due_at = _time(
        "When the courier will arrive; null once delivered. The courier job "
        "delivers what is due",
        allow_none=True,
    )
    delivered_at = _time("When it was delivered; null until then", allow_none=True)

    @validates_schema
    def due_or_delivered(self, data: dict[str, Any], **kwargs: Any) -> None:
        if (data["due_at"] is None) == (data["delivered_at"] is None):
            raise ValidationError("One of due_at and delivered_at, never both.")


# The issues whose refund is the dishes the customer names (T606).
DISH_ISSUES: tuple[str, ...] = ("missing", "wrong")


class IssueReportDocument(StrictSchema):
    """issue_reports/{order_id}: a customer's report of a problem with a
    delivered order, and its refund (T606). One per order, never written over.

    Missing or wrong items refund the dishes named, in full; cold food a
    share of the food; lateness the delivery fee. The refund is 0, with no
    refund_id, when nothing was due.
    """

    order_id = _id("The order: its receipts/{order_id}")
    customer_id = _id("Whose order")
    issue_type = _choice(ISSUE_TYPES, "What went wrong")
    dishes = fields.List(
        fields.Nested(LineSchema),
        required=True,
        validate=_distinct_dishes,
        metadata={
            "description": "The dishes missing or wrong, at the receipt's prices; "
            "empty for cold or late"
        },
    )
    refund = _satang("What was refunded to the card")
    gateway = _choice(GATEWAYS, "Who refunded it")
    refund_id = _id(
        "The refund, as the gateway knows it; null when nothing was refunded",
        allow_none=True,
    )
    reported_at = _time("When the customer reported it")

    @validates_schema
    def dishes_and_refund_fit(self, data: dict[str, Any], **kwargs: Any) -> None:
        if bool(data["dishes"]) != (data["issue_type"] in DISH_ISSUES):
            raise ValidationError("Dishes for missing or wrong items, and only then.")
        if (data["refund_id"] is None) != (data["refund"] == 0):
            raise ValidationError("A refund_id for a refund, and only then.")


class ModelDocument(StrictSchema):
    """models/{version}: a model version in the registry (T310)."""

    version = _id("The model version")
    status = _choice(MODEL_STATUSES, "Only one version is live at a time")
    path = _gs_path("Its model.json in Cloud Storage; model_card.md sits next to it")
    sha256 = fields.String(
        required=True,
        validate=validate.Regexp(r"^[0-9a-f]{64}$"),
        metadata={"description": "model.json's SHA-256, checked before it is used"},
    )
    metrics = fields.Dict(
        required=True,
        keys=fields.String(validate=validate.Length(min=1)),
        values=fields.Float(),
        metadata={"description": "Held-out metrics by name, such as churn_auc"},
    )
    created_at = _time("When it was trained")
    promoted_at = _time("When it last went live; null if never", allow_none=True)


class UserDocument(StrictSchema):
    """users/{uid}: a dashboard user (T303)."""

    uid = _id("Their Firebase Auth uid")
    email = fields.Email(required=True, metadata={"description": "Their sign-in email"})
    role = _choice(ROLES, "Their role; T303 keeps it in step with the custom claim")
    updated_at = _time("When their role last changed")


# Written in the event's own transaction, and deleted once Pub/Sub has
# every message (cfi_api.export).
class OutboxDocument(StrictSchema):
    """outbox/{event_id}: changes on their way to BigQuery (T306, T507)."""

    event_id = fields.UUID(
        required=True,
        metadata={
            "description": "The event that wrote them, as text; for a decision, a "
            "UUID made from its path"
        },
    )
    messages = fields.List(
        fields.String(validate=validate.Length(min=1)),
        required=True,
        validate=validate.Length(min=1),
        metadata={
            "description": "One Pub/Sub message per document the event wrote: "
            "a row of raw.changes, as JSON text"
        },
    )
    created_at = _time("When they were written: each message's written_at")


# --- The registry ---


@dataclass(frozen=True)
class Collection:
    """One collection: where its documents live, their schema, their writer."""

    path: str
    schema: type[Schema]
    one_per: str
    written_by: str


COLLECTIONS: Mapping[str, Collection] = {
    "events": Collection(
        "events/{event_id}", EventDocument, "event received", "the API"
    ),
    "customers": Collection(
        "customers/{customer_id}", CustomerDocument, "customer", "the API"
    ),
    "scores": Collection(
        "customers/{customer_id}/scores/{event_id}",
        ScoreEntryDocument,
        "scoring of an order",
        "the API",
    ),
    "orders": Collection("orders/{order_id}", OrderDocument, "order", "the API"),
    "rules": Collection(
        "rules/{rule_id}", RuleDocument, "automation rule", "the API, for admins"
    ),
    "actions": Collection(
        "actions/{action_id}", ActionDocument, "rule decision", "the rules service"
    ),
    "inbox": Collection(
        "customers/{customer_id}/inbox/{action_id}",
        InboxDocument,
        "in-app message sent",
        "the rules service",
    ),
    "settings": Collection(
        "settings/automations",
        AutomationSettingsDocument,
        "group of settings (one: automations)",
        "admins",
    ),
    "budget": Collection(
        "budget/{day}", BudgetDocument, "local day of spending", "the rules service"
    ),
    "models": Collection(
        "models/{version}", ModelDocument, "model version", "the training pipeline"
    ),
    "users": Collection("users/{uid}", UserDocument, "dashboard user", "admins"),
    "restaurants": Collection(
        "restaurants/{restaurant_id}",
        RestaurantDocument,
        "restaurant, with its menu",
        "admins (python -m cfi_api.restaurants, T602)",
    ),
    "receipts": Collection(
        "receipts/{order_id}",
        ReceiptDocument,
        "order paid for in the ordering app",
        "the API (POST /orders, T603)",
    ),
    "profiles": Collection(
        "profiles/{customer_id}",
        ProfileDocument,
        "customer of the ordering app who saved a delivery address",
        "the API, for that customer (PUT /profiles/{customer_id}/address, T614)",
    ),
    "deliveries": Collection(
        "deliveries/{order_id}",
        DeliveryDocument,
        "order paid for in the ordering app, for 30 days",
        "the API, with the receipt (POST /orders, T603)",
    ),
    "issue_reports": Collection(
        "issue_reports/{order_id}",
        IssueReportDocument,
        "order a customer reported a problem with, and its refund",
        "the API, for that customer (POST .../deliveries/{order_id}/issue, T606)",
    ),
    "outbox": Collection(
        "outbox/{event_id}",
        OutboxDocument,
        "event or rule decision whose changes Pub/Sub does not have yet",
        "the API and the rules service",
    ),
}


# One schema object per collection, made once: making one costs more than
# checking a document with it.
_CHECKERS: Mapping[str, Schema] = {
    name: collection.schema() for name, collection in COLLECTIONS.items()
}


class DocumentError(ValueError):
    """A document that does not fit its collection's schema."""


def check(collection: str, document: Mapping[str, Any]) -> None:
    """Raise DocumentError unless document fits collection's schema."""
    errors = _CHECKERS[collection].validate(document)
    if errors:
        raise DocumentError(f"Not a valid {collection} document: {errors}")


# --- Customers and orders, to documents and back ---


def _latents(scores: Scores) -> dict[str, float]:
    return {name: getattr(scores, name) for name in LATENTS}


def customer_document(customer: Customer, model_version: str) -> dict[str, Any]:
    scores = customer.scores
    return {
        "customer_id": customer.customer_id,
        "expectations": {
            key: {"mean": b.mean, "weight": b.weight, "last_seen": b.last_seen}
            for key, b in customer.baselines.items()
        },
        "latest_order_id": customer.latest_order_id,
        "latest_placed_at": customer.latest_placed_at,
        "scores": None if scores is None else _latents(scores),
        "churn_risk": None if scores is None else scores.churn_risk,
        "quadrant": None if scores is None else scores.quadrant,
        "model_version": model_version,
        "consent": None if customer.consent is None else asdict(customer.consent),
    }


def customer_from_document(document: Mapping[str, Any]) -> Customer:
    scores = None
    if document["scores"] is not None:
        scores = Scores(
            **document["scores"],
            churn_risk=document["churn_risk"],
            quadrant=document["quadrant"],
        )
    return Customer(
        customer_id=document["customer_id"],
        baselines={
            key: Baseline(**value) for key, value in document["expectations"].items()
        },
        latest_order_id=document["latest_order_id"],
        latest_placed_at=document["latest_placed_at"],
        scores=scores,
        # Customers saved before T610 have no consent field: never asked.
        consent=None
        if document.get("consent") is None
        else Consent(**document["consent"]),
    )


def order_document(order: Order) -> dict[str, Any]:
    return {
        "order_id": order.order_id,
        "customer_id": order.customer_id,
        "restaurant_id": order.restaurant_id,
        "placed_at": order.placed_at,
        "promised_eta": order.promised_eta,
        "basket_value": order.basket_value,
        "fees": order.fees,
        "promo_used": order.promo_used,
        "courier_id": order.courier_id,
        "delivered_at": order.delivered_at,
        "issues": [{"issue_type": i.issue_type, "at": i.at} for i in order.issues],
        "ratings": dict(order.ratings),
        "gaps": dict(order.gaps),
    }


def order_from_document(document: Mapping[str, Any]) -> Order:
    return Order(
        document["order_id"],
        document["customer_id"],
        document["placed_at"],
        document["promised_eta"],
        document["gaps"],
        restaurant_id=document["restaurant_id"],
        basket_value=document["basket_value"],
        fees=document["fees"],
        promo_used=document["promo_used"],
        courier_id=document["courier_id"],
        delivered_at=document["delivered_at"],
        issues=tuple(Issue(**issue) for issue in document["issues"]),
        ratings=document["ratings"],
    )


# --- The reference, made from the schemas ---


def _kind(field: fields.Field) -> str:
    if check_id in field.validators:
        return "id"
    if isinstance(field, fields.UUID):
        return "UUID, as text"
    if isinstance(field, fields.DateTime):
        return "timestamp"
    if isinstance(field, fields.Boolean):
        return "boolean"
    if isinstance(field, fields.Integer):
        return "integer"
    if isinstance(field, fields.Float):
        return "number"
    if isinstance(field, fields.Email):
        return "email"
    if isinstance(field, fields.Nested | fields.Dict):
        return "map"
    if isinstance(field, fields.List) and isinstance(field.inner, fields.Nested):
        return "list of maps"
    if isinstance(field, fields.List):
        return "list of strings"
    return "string"


def _limits(field: fields.Field) -> str:
    notes = []
    for rule in field.validators:
        if isinstance(rule, validate.OneOf):
            notes.append("one of " + ", ".join(f"`{c}`" for c in rule.choices))
        elif isinstance(rule, validate.Range):
            notes.append(
                f"{rule.min:g} to {rule.max:g}"
                if rule.max is not None
                else f"{rule.min:g} or more"
            )
    if "keys" in field.metadata:
        notes.append(f"keys {field.metadata['keys']}")
    if field.allow_none:
        notes.append("or null")
    return "; ".join(notes)


def _rows(schema: Schema, prefix: str = "") -> list[str]:
    rows = []
    for name, field in schema.fields.items():
        kind, limits = _kind(field), _limits(field)
        text = field.metadata.get("description", "")
        rows.append(f"| `{prefix}{name}` | {kind} | {limits} | {text} |")
        inner: Schema | None = None
        path = f"{prefix}{name}."
        if isinstance(field, fields.Nested) and field.nested is not EventSchema:
            inner = field.schema
        elif isinstance(field, fields.Dict) and isinstance(
            field.value_field, fields.Nested
        ):
            inner, path = field.value_field.schema, f"{prefix}{name}.{{key}}."
        elif isinstance(field, fields.List) and isinstance(field.inner, fields.Nested):
            inner, path = field.inner.schema, f"{prefix}{name}[]."
        if inner is not None:
            rows += _rows(inner, path)
    return rows


def reference() -> str:
    """fitcore/DOCUMENTS.md: every collection and field, as Markdown."""
    lines = [
        "# Firestore documents",
        "",
        "Made from `fitcore.documents` (T301) by",
        "`python -m fitcore.documents > fitcore/DOCUMENTS.md`; do not edit by hand.",
        "The API checks every document against these schemas before it writes it.",
        "Timestamps carry a timezone and are kept in UTC; money is whole satang.",
    ]
    for collection in COLLECTIONS.values():
        # cleandoc: Python 3.13 strips a docstring's indent itself, 3.12 doesn't.
        doc = re.sub(r"^\S+: ", "", inspect.cleandoc(collection.schema.__doc__ or ""))
        lines += [
            "",
            f"## `{collection.path}`",
            "",
            f"One per {collection.one_per}, written by {collection.written_by}: {doc}",
            "",
            "| Field | Type | Values | Meaning |",
            "| --- | --- | --- | --- |",
            *_rows(collection.schema()),
        ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(reference(), end="")
