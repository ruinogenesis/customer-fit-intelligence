"""POST /orders (T603): a customer's order, priced here and paid in the sandbox.

The app sends what is in the cart, the test card and the total it showed.
The API prices the order again from the catalog (cfi_api.pricing), so the
app's prices are never trusted: if the total is not what the app showed,
the order is refused with 409 and nothing is charged; so is an order from
a customer with no delivery address in their profile (T614). Otherwise
the card is charged (cfi_api.payments), the receipt is kept
(receipts/{order_id}) with a copy of the address it goes to and its
sandbox courier's plan (deliveries/{order_id}, deleted 30 days on; T604),
and order_placed goes through the same steps as POST /events, so the order
is scored like any other.

The app makes order_id once per checkout. Sending the same order again,
say after a lost connection, answers with its receipt and 200, and
charges nothing more.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from fitcore.documents import ReceiptDocument
from fitcore.schemas import SCHEMA_VERSION, EventSchema, StrictSchema, check_id
from flask import abort, current_app
from flask.views import MethodView
from flask_smorest import Blueprint
from marshmallow import ValidationError, fields, validate
from werkzeug.exceptions import HTTPException

from cfi_api.access import ACCESS
from cfi_api.customers import UNSIGNED
from cfi_api.deliveries import plan
from cfi_api.errors import ErrorSchema
from cfi_api.events import as_stored, receive
from cfi_api.export import export
from cfi_api.payments import CARDS
from cfi_api.pricing import NotOnTheMenu, bill
from cfi_api.runtime import payments, publisher, store
from cfi_api.store import Busy, ReceiptExists

blp = Blueprint("orders", __name__, description="Orders from the ordering app")

# The most of one dish, and of different dishes, one order may have.
MOST_OF_A_DISH = 20
MOST_DISHES = 50

# How long an order keeps its copy of the delivery address (T614's choice):
# long enough for issue reports and refunds (T606), then Firestore deletes it.
DELIVERY_RETENTION = timedelta(days=30)

# Where each order's order_placed event_id comes from: the same order, the
# same event, however often it is sent.
_ORDER_EVENTS = uuid5(NAMESPACE_URL, "https://cfi.invalid/orders/order_placed")


def _distinct(lines: list[dict[str, Any]]) -> None:
    ids = [line["dish_id"] for line in lines]
    if len(set(ids)) != len(ids):
        raise ValidationError("Each dish at most once: give it a quantity instead.")


class WantedSchema(StrictSchema):
    dish_id = fields.String(required=True, validate=[validate.Length(min=1), check_id])
    quantity = fields.Integer(
        required=True,
        strict=True,
        validate=validate.Range(min=1, max=MOST_OF_A_DISH),
    )


class OrderSchema(StrictSchema):
    order_id = fields.String(
        required=True,
        validate=[validate.Length(min=1, max=128), check_id],
        metadata={"description": "Made by the app once per checkout"},
    )
    customer_id = fields.String(
        required=True,
        validate=[validate.Length(min=1), check_id],
        metadata={"description": "Who is ordering: a customer's own user id"},
    )
    restaurant_id = fields.String(
        required=True, validate=[validate.Length(min=1), check_id]
    )
    lines = fields.List(
        fields.Nested(WantedSchema),
        required=True,
        validate=[validate.Length(min=1, max=MOST_DISHES), _distinct],
        metadata={"description": "What is in the cart, in its order"},
    )
    card = fields.String(
        required=True,
        validate=validate.OneOf(CARDS),
        metadata={"description": "The sandbox's test card: one pays, one is declined"},
    )
    total = fields.Integer(
        required=True,
        strict=True,
        validate=validate.Range(min=0),
        metadata={"description": "The total the app showed, in satang"},
    )


class Declined(HTTPException):
    code = 402
    description = "The card was declined, so nothing was charged."


def baht(satang: int) -> str:
    whole, part = divmod(satang, 100)
    return f"฿{whole:,}" if part == 0 else f"฿{whole:,}.{part:02}"


def order_placed(receipt: dict[str, Any]) -> dict[str, Any]:
    """The order_placed event for a receipt, as POST /events would store it.

    Made from the receipt alone, so it comes out the same every time.
    """
    raw = {
        "event_id": str(uuid5(_ORDER_EVENTS, receipt["order_id"])),
        "type": "order_placed",
        "customer_id": receipt["customer_id"],
        "occurred_at": receipt["placed_at"].isoformat(),
        "schema_version": SCHEMA_VERSION,
        "payload": {
            "order_id": receipt["order_id"],
            "restaurant_id": receipt["restaurant_id"],
            "basket_value": receipt["food"],
            "fees": receipt["delivery_fee"] + receipt["small_order_fee"],
            "promised_eta": receipt["promised_eta"].isoformat(),
            "promo_used": False,
        },
    }
    return as_stored(EventSchema().load(raw))


def record(receipt: dict[str, Any]) -> None:
    """Score the receipt's order_placed and send it on, as POST /events does.

    The order is paid for by now, so a failure here is logged, not
    answered: the customer has their receipt either way. Sending the same
    order again records it then, or finds it recorded already.
    """
    event = order_placed(receipt)
    db = store()
    try:
        _, _, entry = db.handle(event, lambda reader: receive(event, reader))
    except (HTTPException, Busy) as err:
        current_app.logger.error(
            "Order %s is paid for, but its order_placed was not recorded: %s",
            receipt["order_id"],
            err,
        )
        return
    to_bigquery = publisher()
    if to_bigquery is not None:
        export(db, to_bigquery, entry, datetime.now(UTC))


def again(receipt: dict[str, Any], order: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """The answer to an order sent before: its receipt, if it is the same."""
    sent = [(line["dish_id"], line["quantity"]) for line in order["lines"]]
    kept = [(line["dish_id"], line["quantity"]) for line in receipt["lines"]]
    if (
        receipt["customer_id"] != order["customer_id"]
        or receipt["restaurant_id"] != order["restaurant_id"]
        or kept != sent
    ):
        abort(409, description="This order_id was used for a different order.")
    record(receipt)
    return receipt, 200


@blp.route("/orders")
class Orders(MethodView):
    @blp.arguments(OrderSchema)
    @blp.response(201, ReceiptDocument)
    @blp.alt_response(
        200, schema=ReceiptDocument, description="Sent before: its receipt"
    )
    @blp.alt_response(401, schema=ErrorSchema, description=UNSIGNED)
    @blp.alt_response(
        402, schema=ErrorSchema, description="The card was declined: nothing charged"
    )
    @blp.alt_response(
        403, schema=ErrorSchema, description="A customer orders for themselves only"
    )
    @blp.alt_response(
        409,
        schema=ErrorSchema,
        description="No delivery address saved, the restaurant is closed, a "
        "dish is gone, the total has changed, or the order_id was used for "
        "another order: nothing charged",
    )
    @blp.doc(security=ACCESS["orders.Orders", "POST"].security)
    def post(self, order: dict[str, Any]) -> Any:
        """Price an order, take payment and keep its receipt."""
        db = store()
        found = db.find_receipt(order["order_id"])
        if found is not None:
            return again(found, order)
        profile = db.find_profile(order["customer_id"])
        if profile is None:
            abort(409, description="Add a delivery address in your profile first.")
        restaurant = db.find_restaurant(order["restaurant_id"])
        if restaurant is None or not restaurant["open"]:
            abort(409, description="This restaurant isn't taking orders right now.")
        try:
            priced = bill(restaurant, order["lines"])
        except NotOnTheMenu:
            abort(409, description="Something in your cart is no longer on the menu.")
        if priced.total != order["total"]:
            abort(
                409,
                description=f"The total has changed to {baht(priced.total)}. "
                "Check your cart and pay again.",
            )
        gateway = payments()
        charge = gateway.charge(priced.total, order["card"], order["order_id"])
        if not charge.approved:
            raise Declined()
        placed_at = datetime.now(UTC).replace(microsecond=0)
        receipt = {
            "order_id": order["order_id"],
            "customer_id": order["customer_id"],
            "restaurant_id": restaurant["restaurant_id"],
            "restaurant_name": restaurant["name"],
            "lines": priced.lines,
            "food": priced.food,
            "delivery_fee": priced.delivery_fee,
            "small_order_fee": priced.small_order_fee,
            "total": priced.total,
            "gateway": gateway.gateway,
            "charge_id": charge.charge_id,
            "placed_at": placed_at,
            "promised_eta": placed_at
            + timedelta(minutes=restaurant["delivery_minutes"]),
        }
        courier_id, due_at = plan(
            order["order_id"],
            placed_at,
            timedelta(minutes=restaurant["delivery_minutes"]),
        )
        delivery = {
            "order_id": order["order_id"],
            "customer_id": order["customer_id"],
            "address": profile["address"],
            "courier_note": profile["courier_note"],
            "expires_at": placed_at + DELIVERY_RETENTION,
            "courier_id": courier_id,
            "due_at": due_at,
            "delivered_at": None,
        }
        try:
            db.add_receipt(receipt, delivery)
        except ReceiptExists:
            # The same order, sent twice at once: the other one kept it.
            kept = db.find_receipt(order["order_id"])
            assert kept is not None
            return again(kept, order)
        record(receipt)
        return receipt
