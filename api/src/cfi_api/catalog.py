"""GET /catalog (T602): the restaurants the ordering app shows, with menus.

Anyone signed in reads it: a customer of the ordering app (T601) or staff.
It is small, about 40 restaurants and 300 dishes, so the app reads it once
and searches it as the customer types. Restaurants that are not open are
left out. python -m cfi_api.restaurants writes the catalog; apps cannot
read restaurants/ in Firestore, so this is the one way to see it.

It also carries the small-order rule (cfi_api.pricing, T603), so the app
shows every fee before the customer pays, exactly as POST /orders charges.
"""

from typing import Any

from fitcore.documents import RestaurantDocument
from flask.views import MethodView
from flask_smorest import Blueprint
from marshmallow import Schema, fields

from cfi_api.access import ACCESS
from cfi_api.customers import UNSIGNED
from cfi_api.errors import ErrorSchema
from cfi_api.pricing import SMALL_ORDER_FEE, SMALL_ORDER_UNDER
from cfi_api.runtime import store

blp = Blueprint("catalog", __name__, description="Restaurants and their menus")


class SmallOrderSchema(Schema):
    fee = fields.Integer(
        required=True,
        metadata={
            "description": "Added to an order whose food comes to less than under"
        },
    )
    under = fields.Integer(
        required=True,
        metadata={"description": "Food worth this much or more pays no fee"},
    )


class CatalogSchema(Schema):
    restaurants = fields.List(
        fields.Nested(RestaurantDocument, exclude=("open", "updated_at")),
        required=True,
        metadata={
            "description": "Every open restaurant, by name, with its menu; "
            "money in satang"
        },
    )
    small_order = fields.Nested(
        SmallOrderSchema,
        required=True,
        metadata={"description": "The small-order fee, in satang (T603)"},
    )


@blp.route("/catalog")
class Catalog(MethodView):
    @blp.response(200, CatalogSchema)
    @blp.alt_response(401, schema=ErrorSchema, description=UNSIGNED)
    @blp.doc(security=ACCESS["catalog.Catalog", "GET"].security)
    def get(self) -> Any:
        """Every open restaurant, by name, with its menu."""
        open_ = [r for r in store().list_restaurants() if r["open"]]
        small_order = {"fee": SMALL_ORDER_FEE, "under": SMALL_ORDER_UNDER}
        return {"restaurants": open_, "small_order": small_order}
