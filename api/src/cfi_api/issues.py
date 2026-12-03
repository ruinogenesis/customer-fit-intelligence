"""Reporting a problem with an order, and refunding it at once (T606).

A customer reports a problem with one of their delivered orders, once,
within REPORT_FOR of its delivery: POST
/profiles/{customer_id}/deliveries/{order_id}/issue. What it refunds goes by
what went wrong:

- missing or wrong items: the dishes the customer names, in full, at the
  receipt's prices;
- cold food: COLD_SHARE of the food, as the simulator refunds it;
- late: the delivery fee, and only for an order that arrived at least a
  minute after its promise, as the app rounds it (LATE_FROM).

The sandbox refunds the card (cfi_api.payments), and the report is kept in
issue_reports/{order_id}. Then two events are recorded, scored as POST
/events would score them: order_issue, which brings the rules that fire on
an issue (Service recovery, through the rules service), and a support_case
that opens and closes at once with the refund. Afterwards the customer may
say how it was handled, 1 to 5 stars, once: POST .../issue/satisfaction
records the case again with its satisfaction, which measures x8.

Every event_id comes from the order id, so sending the same report or answer
again records nothing twice, and answers as the first time did.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from fitcore.documents import DISH_ISSUES, LineSchema
from fitcore.schemas import ISSUE_TYPES, SCHEMA_VERSION, EventSchema, check_id
from fitcore.sim_events import REFUND_SHARE
from flask import abort
from flask.views import MethodView
from flask_smorest import Blueprint
from flask_smorest import abort as abort_with
from marshmallow import Schema, ValidationError, fields, validate, validates_schema
from werkzeug.exceptions import HTTPException

from cfi_api.access import ACCESS
from cfi_api.customers import UNSIGNED
from cfi_api.errors import ErrorSchema
from cfi_api.events import RETRY_AFTER, as_stored, receive
from cfi_api.export import export
from cfi_api.runtime import payments, publisher, store
from cfi_api.store import Busy, ReportExists, Store

logger = logging.getLogger(__name__)

blp = Blueprint("issues", __name__, description="Reporting a problem with an order")

# How long after its delivery an order may be reported: as long as home asks
# how it was (cfi_api.deliveries.RATE_FOR).
REPORT_FOR = timedelta(hours=24)

# The share of the food that cold food refunds: the simulator's.
COLD_SHARE = REFUND_SHARE

# How late an order must be for lateness to refund the delivery fee: a
# minute, as the app rounds it (30 seconds or more rounds up to a minute).
LATE_FROM = timedelta(seconds=30)

# Where each order's events come from: one of each per order.
_ISSUE_EVENTS = uuid5(NAMESPACE_URL, "https://cfi.invalid/orders/order_issue")
_CASE_EVENTS = uuid5(NAMESPACE_URL, "https://cfi.invalid/orders/support_case")
_ANSWER_EVENTS = uuid5(
    NAMESPACE_URL, "https://cfi.invalid/orders/support_case/satisfaction"
)

NO_ORDER = "There is no such order."
NO_REPORT = "This order has no report."
_TRY_AGAIN = "Too busy to finish the report; send it again shortly."


class ReportedDishSchema(Schema):
    dish_id = fields.String(required=True, validate=validate.Length(min=1))
    quantity = fields.Integer(
        strict=True,
        load_default=None,
        validate=validate.Range(min=1),
        metadata={"description": "How many of it; all of them when left out"},
    )


class ReportSchema(Schema):
    issue_type = fields.String(
        required=True,
        validate=validate.OneOf(ISSUE_TYPES),
        metadata={"description": "missing, wrong, cold or late"},
    )
    dishes = fields.List(
        fields.Nested(ReportedDishSchema),
        load_default=list,
        metadata={
            "description": "For missing or wrong: which dishes, from the order; "
            "none otherwise"
        },
    )

    @validates_schema
    def dishes_fit(self, data: dict[str, Any], **kwargs: Any) -> None:
        named = data["dishes"]
        if data["issue_type"] in DISH_ISSUES and not named:
            raise ValidationError("Name the dishes that were missing or wrong.")
        if data["issue_type"] not in DISH_ISSUES and named:
            raise ValidationError("Only missing or wrong items name dishes.")
        ids = [dish["dish_id"] for dish in named]
        if len(set(ids)) != len(ids):
            raise ValidationError("Each dish once: give it a quantity instead.")


class ReportAnswerSchema(Schema):
    order_id = fields.String(required=True)
    issue_type = fields.String(required=True)
    dishes = fields.List(fields.Nested(LineSchema), required=True)
    refund = fields.Integer(
        required=True, metadata={"description": "Refunded to the card, in satang"}
    )
    reported_at = fields.AwareDateTime(required=True)


class SatisfactionSchema(Schema):
    satisfaction = fields.Integer(
        required=True,
        strict=True,
        validate=validate.Range(min=1, max=5),
        metadata={"description": "How the problem was handled, 1 to 5 stars"},
    )


class SatisfactionAnswerSchema(SatisfactionSchema):
    order_id = fields.String(required=True)


def _event(
    namespace: Any,
    kind: str,
    report: dict[str, Any],
    at: datetime,
    payload: dict[str, Any],
) -> dict[str, Any]:
    raw = {
        "event_id": str(uuid5(namespace, report["order_id"])),
        "type": kind,
        "customer_id": report["customer_id"],
        "occurred_at": at.isoformat(),
        "schema_version": SCHEMA_VERSION,
        "payload": payload,
    }
    return as_stored(EventSchema().load(raw))


def _case(report: dict[str, Any]) -> dict[str, Any]:
    """The support case's payload: opened as the problem was reported."""
    return {
        "case_id": f"{report['order_id']}-case",
        "order_id": report["order_id"],
        "opened_at": report["reported_at"].isoformat(),
        "refund_amount": report["refund"],
    }


def order_issue(report: dict[str, Any]) -> dict[str, Any]:
    """The report's order_issue, as POST /events would store it."""
    payload = {"order_id": report["order_id"], "issue_type": report["issue_type"]}
    return _event(_ISSUE_EVENTS, "order_issue", report, report["reported_at"], payload)


def case_refunded(report: dict[str, Any]) -> dict[str, Any]:
    """The report's support_case, opened and closed at once with the refund."""
    return _event(
        _CASE_EVENTS, "support_case", report, report["reported_at"], _case(report)
    )


def case_answered(
    report: dict[str, Any], satisfaction: int, at: datetime
) -> dict[str, Any]:
    """The support_case again, with how the customer says it was handled."""
    payload = {**_case(report), "satisfaction": satisfaction}
    return _event(_ANSWER_EVENTS, "support_case", report, at, payload)


def refund_for(
    receipt: dict[str, Any], delivered_at: datetime, report: dict[str, Any]
) -> tuple[list[dict[str, Any]], int]:
    """The dishes a report names, at the receipt's prices, and what it
    refunds. Aborts with 409 for a dish not in the order, more of one than
    was ordered, or lateness on an order that was on time."""
    issue = report["issue_type"]
    if issue == "late":
        if delivered_at - receipt["promised_eta"] < LATE_FROM:
            abort(409, description="It arrived on time, so lateness refunds nothing.")
        return [], receipt["delivery_fee"]
    if issue == "cold":
        return [], round(receipt["food"] * COLD_SHARE)
    lines = {line["dish_id"]: line for line in receipt["lines"]}
    dishes = []
    for named in report["dishes"]:
        line = lines.get(named["dish_id"])
        if line is None:
            abort(409, description=f"{named['dish_id']} was not in this order.")
        quantity = named["quantity"] or line["quantity"]
        if quantity > line["quantity"]:
            abort(
                409, description=f"The order had {line['quantity']} of {line['name']}."
            )
        dishes.append({**line, "quantity": quantity})
    return dishes, sum(dish["price"] * dish["quantity"] for dish in dishes)


def _record(db: Store, event: dict[str, Any], permanent: bool) -> None:
    """Score event as POST /events would, and send it on. Aborts with 503
    when it should be sent again: no model to score with, or too busy. With
    permanent, a lasting refusal (409) is logged rather than answered: the
    refund is made either way."""
    try:
        _, _, entry = db.handle(event, lambda reader: receive(event, reader))
    except Busy:
        abort_with(503, message=_TRY_AGAIN, headers={"Retry-After": str(RETRY_AFTER)})
    except HTTPException as err:
        if err.code == 503 or not permanent:
            raise
        logger.error(
            "Order %s's %s was refused: %s",
            event["payload"]["order_id"],
            event["type"],
            err.description,
        )
        return
    to_bigquery = publisher()
    if to_bigquery is not None:
        export(db, to_bigquery, entry, datetime.now(UTC))


def _recorded(db: Store, report: dict[str, Any]) -> dict[str, Any]:
    """Record the report's two events (again, if they were before), and
    answer with it."""
    _record(db, order_issue(report), permanent=True)
    _record(db, case_refunded(report), permanent=True)
    return report


def _same(
    report: dict[str, Any], sent: dict[str, Any], receipt: dict[str, Any]
) -> bool:
    """Whether sent is the report sent again: the same problem, and the same
    dishes (a dish sent with no quantity is all of it, as the receipt says)."""
    if report["issue_type"] != sent["issue_type"]:
        return False
    ordered = {line["dish_id"]: line["quantity"] for line in receipt["lines"]}
    kept = {dish["dish_id"]: dish["quantity"] for dish in report["dishes"]}
    named = {
        dish["dish_id"]: dish["quantity"] or ordered.get(dish["dish_id"])
        for dish in sent["dishes"]
    }
    return kept == named


def _checked(*ids: str) -> None:
    try:
        for value in ids:
            check_id(value)
    except ValidationError:
        abort(404, description=NO_ORDER)


@blp.route("/profiles/<customer_id>/deliveries/<order_id>/issue")
class Issue(MethodView):
    @blp.arguments(ReportSchema)
    @blp.response(201, ReportAnswerSchema)
    @blp.alt_response(
        200,
        schema=ReportAnswerSchema,
        description="Reported before, the same: the first answer, refunded once",
    )
    @blp.alt_response(401, schema=ErrorSchema, description=UNSIGNED)
    @blp.alt_response(
        403, schema=ErrorSchema, description="A customer reports their own only"
    )
    @blp.alt_response(
        404, schema=ErrorSchema, description="Not their order, or over 30 days old"
    )
    @blp.alt_response(
        409,
        schema=ErrorSchema,
        description="Not delivered yet, over 24 hours since it was, reported "
        "already, a dish not in the order, or late when it was on time",
    )
    @blp.alt_response(
        503,
        schema=ErrorSchema,
        description="No model is loaded, or too busy: send it again shortly, "
        "and it is refunded once",
    )
    @blp.doc(security=ACCESS["issues.Issue", "POST"].security)
    def post(self, sent: dict[str, Any], customer_id: str, order_id: str) -> Any:
        """Report a problem with one of the customer's delivered orders, once,
        and refund it at once."""
        _checked(customer_id, order_id)
        db = store()
        delivery = db.find_delivery(order_id)
        receipt = db.find_receipt(order_id)
        if (
            delivery is None
            or receipt is None
            or delivery["customer_id"] != customer_id
            or "due_at" not in delivery  # paid for before T604: no courier
        ):
            abort(404, description=NO_ORDER)
        delivered_at = delivery["delivered_at"]
        if delivered_at is None:
            abort(409, description="This order has not been delivered yet.")
        before = db.find_issue_report(order_id)
        if before is not None:
            if not _same(before, sent, receipt):
                abort(409, description="This order has been reported already.")
            return _recorded(db, before), 200
        now = datetime.now(UTC)
        if now - delivered_at > REPORT_FOR:
            abort(
                409,
                description="It is over 24 hours since this order was delivered.",
            )
        dishes, amount = refund_for(receipt, delivered_at, sent)
        gateway = payments()
        refund_id = (
            gateway.refund(receipt["charge_id"], amount, order_id).refund_id
            if amount > 0
            else None
        )
        report = {
            "order_id": order_id,
            "customer_id": customer_id,
            "issue_type": sent["issue_type"],
            "dishes": dishes,
            "refund": amount,
            "gateway": gateway.gateway,
            "refund_id": refund_id,
            "reported_at": now,
        }
        try:
            db.add_issue_report(report)
        except ReportExists:
            # Another report came first: the same one sent twice at once,
            # or a different one.
            first = db.find_issue_report(order_id)
            if first is None or not _same(first, sent, receipt):
                abort(409, description="This order has been reported already.")
            return _recorded(db, first), 200
        return _recorded(db, report)


@blp.route("/profiles/<customer_id>/deliveries/<order_id>/issue/satisfaction")
class Satisfaction(MethodView):
    @blp.arguments(SatisfactionSchema)
    @blp.response(201, SatisfactionAnswerSchema)
    @blp.alt_response(
        200,
        schema=SatisfactionAnswerSchema,
        description="Answered before with the same stars: the first answer",
    )
    @blp.alt_response(401, schema=ErrorSchema, description=UNSIGNED)
    @blp.alt_response(
        403, schema=ErrorSchema, description="A customer answers for their own only"
    )
    @blp.alt_response(404, schema=ErrorSchema, description="No report of theirs")
    @blp.alt_response(
        409, schema=ErrorSchema, description="Answered already with other stars"
    )
    @blp.alt_response(
        503,
        schema=ErrorSchema,
        description="No model is loaded, or too busy: send it again shortly",
    )
    @blp.doc(security=ACCESS["issues.Satisfaction", "POST"].security)
    def post(self, sent: dict[str, int], customer_id: str, order_id: str) -> Any:
        """Say how a reported problem was handled, 1 to 5 stars, once.

        Recorded as the report's support_case again, with its satisfaction,
        which measures x8.
        """
        _checked(customer_id, order_id)
        db = store()
        report = db.find_issue_report(order_id)
        if report is None or report["customer_id"] != customer_id:
            abort(404, description=NO_REPORT)
        stars = sent["satisfaction"]
        event = case_answered(report, stars, datetime.now(UTC))
        before = db.find_event(event["event_id"])
        if before is not None:
            if before.event["payload"]["satisfaction"] != stars:
                abort(409, description="This report has been answered already.")
            return {"order_id": order_id, "satisfaction": stars}, 200
        _record(db, event, permanent=False)
        return {"order_id": order_id, "satisfaction": stars}
