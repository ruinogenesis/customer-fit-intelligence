"""What an order costs (T603): the food, the delivery fee and the small-order fee.

The API prices every order itself, from the catalog, so a price the app
sends is never trusted. The app shows the same bill before the customer
pays: GET /catalog carries each restaurant's delivery fee and the
small-order rule below, so the cart can say what it will cost, and what
to add to skip the small-order fee, without asking the API.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

# The small-order fee, in satang: charged when the food comes to less than
# SMALL_ORDER_UNDER. Fixed for every restaurant, chosen on 2026-12-01.
SMALL_ORDER_FEE = 20_00
SMALL_ORDER_UNDER = 100_00


class NotOnTheMenu(ValueError):
    """A dish the restaurant's menu does not have."""


@dataclass(frozen=True)
class Bill:
    """What an order costs, in satang, with each line as the menu has it."""

    lines: list[dict[str, Any]]
    food: int
    delivery_fee: int
    small_order_fee: int

    @property
    def total(self) -> int:
        return self.food + self.delivery_fee + self.small_order_fee


def small_order_fee(food: int) -> int:
    """The small-order fee for food worth this much."""
    return SMALL_ORDER_FEE if food < SMALL_ORDER_UNDER else 0


def bill(restaurant: Mapping[str, Any], wanted: Sequence[Mapping[str, Any]]) -> Bill:
    """The bill for wanted ({dish_id, quantity} each) from restaurant.

    Lines keep wanted's order and take their names and prices from the
    menu. Raises NotOnTheMenu for a dish the menu does not have.
    """
    menu = {dish["dish_id"]: dish for dish in restaurant["dishes"]}
    lines = []
    for item in wanted:
        dish = menu.get(item["dish_id"])
        if dish is None:
            raise NotOnTheMenu(item["dish_id"])
        lines.append(
            {
                "dish_id": dish["dish_id"],
                "name": dish["name"],
                "price": dish["price"],
                "quantity": item["quantity"],
            }
        )
    food = sum(line["price"] * line["quantity"] for line in lines)
    return Bill(lines, food, restaurant["delivery_fee"], small_order_fee(food))
