"""/profiles/{customer_id}/address (T614): where a customer wants orders delivered.

A customer of the ordering app keeps one delivery address and an optional
note for the courier, and reads, changes and deletes it here, for
themselves only (admins may too). It is kept in profiles/{customer_id},
for delivery alone: the PDPA's contract basis, as the privacy notice says.
It is not exported to BigQuery, not scored and not on the dashboard, and
apps cannot read profiles/ in Firestore. POST /orders (T603) needs it and
copies it onto each order, in deliveries/{order_id}, for 30 days.
"""

from datetime import UTC, datetime
from typing import Any

from fitcore.documents import LONGEST_ADDRESS, LONGEST_NOTE, ProfileDocument
from fitcore.schemas import StrictSchema, check_id
from flask import abort
from flask.views import MethodView
from flask_smorest import Blueprint
from marshmallow import ValidationError, fields, pre_load, validate

from cfi_api.access import ACCESS
from cfi_api.customers import UNSIGNED
from cfi_api.errors import ErrorSchema
from cfi_api.runtime import store

blp = Blueprint("profiles", __name__, description="A customer's delivery address")


class AddressSchema(StrictSchema):
    address = fields.String(
        required=True,
        validate=validate.Length(min=1, max=LONGEST_ADDRESS),
        metadata={"description": "Where to deliver, as the customer writes it"},
    )
    courier_note = fields.String(
        load_default="",
        validate=validate.Length(max=LONGEST_NOTE),
        metadata={"description": "For the courier, such as where to leave it"},
    )

    @pre_load
    def trim(self, data: Any, **kwargs: Any) -> Any:
        """Spaces and blank lines around what was typed are not kept."""
        if isinstance(data, dict):
            return {
                name: value.strip() if isinstance(value, str) else value
                for name, value in data.items()
            }
        return data


def _checked(customer_id: str) -> str:
    try:
        check_id(customer_id)
    except ValidationError:
        abort(404, description="There is no such customer.")
    return customer_id


@blp.route("/profiles/<customer_id>/address")
class Address(MethodView):
    @blp.response(200, ProfileDocument)
    @blp.alt_response(401, schema=ErrorSchema, description=UNSIGNED)
    @blp.alt_response(
        403, schema=ErrorSchema, description="A customer reads their own only"
    )
    @blp.alt_response(404, schema=ErrorSchema, description="No address saved")
    @blp.doc(security=ACCESS["profiles.Address", "GET"].security)
    def get(self, customer_id: str) -> Any:
        """The customer's delivery address."""
        profile = store().find_profile(_checked(customer_id))
        if profile is None:
            abort(404, description="No delivery address is saved.")
        return profile

    @blp.arguments(AddressSchema)
    @blp.response(200, ProfileDocument)
    @blp.alt_response(401, schema=ErrorSchema, description=UNSIGNED)
    @blp.alt_response(
        403, schema=ErrorSchema, description="A customer changes their own only"
    )
    @blp.doc(security=ACCESS["profiles.Address", "PUT"].security)
    def put(self, address: dict[str, Any], customer_id: str) -> Any:
        """Save the customer's delivery address, over the one before."""
        profile = {
            "customer_id": _checked(customer_id),
            "address": address["address"],
            "courier_note": address["courier_note"],
            "updated_at": datetime.now(UTC),
        }
        store().put_profile(profile)
        return profile

    @blp.response(204)
    @blp.alt_response(401, schema=ErrorSchema, description=UNSIGNED)
    @blp.alt_response(
        403, schema=ErrorSchema, description="A customer deletes their own only"
    )
    @blp.doc(security=ACCESS["profiles.Address", "DELETE"].security)
    def delete(self, customer_id: str) -> None:
        """Delete the customer's delivery address; nothing saved is fine."""
        store().delete_profile(_checked(customer_id))
