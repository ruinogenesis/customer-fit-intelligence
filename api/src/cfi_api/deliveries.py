"""The sandbox courier and live tracking (T604).

Every paid order gets a sandbox courier and a planned arrival when it is
paid for (plan; POST /orders keeps both in deliveries/{order_id}): the
promise, give or take, as the simulator's deliveries are. Once a minute
Cloud Scheduler calls the rules service's POST /deliver, which delivers
what is due (deliver_due): it records order_delivered at the planned time,
scored as POST /events scores it, so orders/{order_id} holds the promised
time and the actual one. Every order is delivered, whether anyone is
watching or not.

A customer follows their orders here, for themselves only (admins may
too): GET /profiles/{customer_id}/deliveries lists those not yet delivered,
and GET /profiles/{customer_id}/deliveries/{order_id} tracks one:
preparing for the first half of the wait, then on the way, then delivered,
each with the promised time and when it arrives (or did).
"""

import hashlib
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import NAMESPACE_URL, uuid5

import numpy as np
from fitcore.schemas import SCHEMA_VERSION, EventSchema, check_id
from fitcore.sim_orders import LATENESS_MEAN, LATENESS_SPREAD, PROMISE_LOW
from flask import abort
from flask.views import MethodView
from flask_smorest import Blueprint
from marshmallow import Schema, ValidationError, fields, validate
from werkzeug.exceptions import HTTPException

from cfi_api.access import ACCESS
from cfi_api.customers import UNSIGNED
from cfi_api.errors import ErrorSchema
from cfi_api.events import as_stored, receive
from cfi_api.export import export
from cfi_api.runtime import publisher, store
from cfi_api.store import Busy, Store

logger = logging.getLogger(__name__)

blp = Blueprint("deliveries", __name__, description="Following an order to the door")

# The sandbox's couriers: courier-sandbox-00 to -19.
COURIERS = 20

# How many deliveries one call of the courier job settles, oldest first; a
# call that leaves some due leaves them for the next minute's.
DUE_AT_ONCE = 50

PREPARING = "preparing"
ON_THE_WAY = "on_the_way"
DELIVERED = "delivered"
STATUSES: tuple[str, ...] = (PREPARING, ON_THE_WAY, DELIVERED)

# Where each order's order_delivered event_id comes from: one per order.
_DELIVERED_EVENTS = uuid5(NAMESPACE_URL, "https://cfi.invalid/orders/order_delivered")


def plan(
    order_id: str, placed_at: datetime, promise: timedelta
) -> tuple[str, datetime]:
    """The sandbox courier for an order, and when it will arrive.

    The promise, LATENESS_MEAN minutes late on average and LATENESS_SPREAD
    either way, as the simulator's deliveries are (fitcore.sim_orders), and
    never sooner than PROMISE_LOW minutes. Drawn from the order id, so the
    same order always gets the same plan.
    """
    seed = int.from_bytes(hashlib.sha256(order_id.encode()).digest()[:8], "big")
    rng = np.random.default_rng(seed)
    late = LATENESS_MEAN + LATENESS_SPREAD * rng.standard_normal()
    minutes = max(PROMISE_LOW, promise.total_seconds() / 60 + late)
    courier = f"courier-sandbox-{int(rng.integers(COURIERS)):02d}"
    return courier, placed_at + timedelta(seconds=round(minutes * 60))


def order_delivered(delivery: dict[str, Any], at: datetime) -> dict[str, Any]:
    """The order_delivered event for a delivery that arrived at at, as POST
    /events would store it; the same every time for the same delivery."""
    raw = {
        "event_id": str(uuid5(_DELIVERED_EVENTS, delivery["order_id"])),
        "type": "order_delivered",
        "customer_id": delivery["customer_id"],
        "occurred_at": at.isoformat(),
        "schema_version": SCHEMA_VERSION,
        "payload": {
            "order_id": delivery["order_id"],
            "courier_id": delivery["courier_id"],
        },
    }
    return as_stored(EventSchema().load(raw))


def _settle(db: Store, event: dict[str, Any]) -> bool:
    """Score event as POST /events would, and send it on. Whether it is
    settled: recorded (now or before), or refused for good, which is logged.
    False when it should be tried again: no model to score with, or too busy.
    """
    try:
        _, _, entry = db.handle(event, lambda reader: receive(event, reader))
    except Busy:
        return False
    except HTTPException as err:
        if err.code == 503:
            logger.warning("A delivery waits: %s", err.description)
            return False
        logger.error(
            "Order %s was delivered, but its order_delivered was refused: %s",
            event["payload"]["order_id"],
            err.description,
        )
        return True
    to_bigquery = publisher()
    if to_bigquery is not None:
        export(db, to_bigquery, entry, datetime.now(UTC))
    return True


def deliver_due(db: Store, now: datetime, limit: int = DUE_AT_ONCE) -> int:
    """Deliver up to limit orders due by now, oldest first: each one's
    order_delivered at its planned time, then the delivery marked delivered.
    How many were delivered. Runs in an app with a model (live_model)."""
    delivered = 0
    for delivery in db.due_deliveries(now, limit):
        at = delivery["due_at"]
        if not _settle(db, order_delivered(delivery, at)):
            continue
        db.deliver(delivery["order_id"], at)
        delivered += 1
    return delivered


def tracking(
    receipt: dict[str, Any], delivery: dict[str, Any], now: datetime
) -> dict[str, Any]:
    """Where an order is: preparing for the first half of the wait, then on
    the way until it is delivered. eta is when it arrives, or did."""
    placed_at = receipt["placed_at"]
    delivered_at = delivery["delivered_at"]
    eta = delivered_at if delivered_at is not None else delivery["due_at"]
    if delivered_at is not None:
        status = DELIVERED
    elif now < placed_at + (eta - placed_at) / 2:
        status = PREPARING
    else:
        status = ON_THE_WAY
    return {
        "order_id": receipt["order_id"],
        "restaurant_name": receipt["restaurant_name"],
        "status": status,
        "placed_at": placed_at,
        "promised_eta": receipt["promised_eta"],
        "eta": eta,
    }


class TrackingSchema(Schema):
    order_id = fields.String(required=True)
    restaurant_name = fields.String(required=True)
    status = fields.String(
        required=True,
        validate=validate.OneOf(STATUSES),
        metadata={"description": "preparing, then on_the_way, then delivered"},
    )
    placed_at = fields.AwareDateTime(required=True)
    promised_eta = fields.AwareDateTime(
        required=True, metadata={"description": "When it was promised"}
    )
    eta = fields.AwareDateTime(
        required=True,
        metadata={"description": "When it arrives, as the courier goes; or did"},
    )


class OnTheirWaySchema(Schema):
    deliveries = fields.List(
        fields.Nested(TrackingSchema),
        required=True,
        metadata={"description": "Not yet delivered, soonest first"},
    )


def _followed(delivery: dict[str, Any]) -> bool:
    """Whether a delivery has a courier to follow: one written before T604
    has none (and is gone 30 days on)."""
    return "due_at" in delivery


def _checked(*ids: str) -> None:
    try:
        for value in ids:
            check_id(value)
    except ValidationError:
        abort(404, description="There is no such order.")


@blp.route("/profiles/<customer_id>/deliveries")
class Deliveries(MethodView):
    @blp.response(200, OnTheirWaySchema)
    @blp.alt_response(401, schema=ErrorSchema, description=UNSIGNED)
    @blp.alt_response(
        403, schema=ErrorSchema, description="A customer follows their own only"
    )
    @blp.doc(security=ACCESS["deliveries.Deliveries", "GET"].security)
    def get(self, customer_id: str) -> Any:
        """The customer's orders not yet delivered, soonest first."""
        _checked(customer_id)
        db = store()
        now = datetime.now(UTC)
        on_their_way = []
        for delivery in db.customer_deliveries(customer_id):
            if not _followed(delivery) or delivery["delivered_at"] is not None:
                continue
            receipt = db.find_receipt(delivery["order_id"])
            if receipt is not None:
                on_their_way.append(tracking(receipt, delivery, now))
        on_their_way.sort(key=lambda each: each["eta"])
        return {"deliveries": on_their_way}


@blp.route("/profiles/<customer_id>/deliveries/<order_id>")
class Delivery(MethodView):
    @blp.response(200, TrackingSchema)
    @blp.alt_response(401, schema=ErrorSchema, description=UNSIGNED)
    @blp.alt_response(
        403, schema=ErrorSchema, description="A customer follows their own only"
    )
    @blp.alt_response(
        404,
        schema=ErrorSchema,
        description="Not their order, or over 30 days old",
    )
    @blp.doc(security=ACCESS["deliveries.Delivery", "GET"].security)
    def get(self, customer_id: str, order_id: str) -> Any:
        """Where one of the customer's orders is."""
        _checked(customer_id, order_id)
        db = store()
        delivery = db.find_delivery(order_id)
        receipt = db.find_receipt(order_id)
        if (
            delivery is None
            or receipt is None
            or delivery["customer_id"] != customer_id
            or not _followed(delivery)
        ):
            abort(404, description="There is no such order.")
        return tracking(receipt, delivery, datetime.now(UTC))
