"""T602: the simulated restaurants and their menus."""

from datetime import UTC, datetime

from fitcore.documents import check
from fitcore.sim_catalog import CUISINES, DISHES, NAMES, catalog, restaurant_ids
from fitcore.sim_events import RESTAURANTS, simulate_events

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def test_every_restaurant_the_simulator_orders_from_has_a_document() -> None:
    documents = catalog(T0)
    assert [d["restaurant_id"] for d in documents] == restaurant_ids()
    ordered = {
        e["payload"]["restaurant_id"]
        for e in simulate_events(30, seed=6, days=30.0)
        if e["type"] == "order_placed"
    }
    assert ordered <= set(restaurant_ids())
    for document in documents:
        check("restaurants", document)


def test_the_catalog_comes_out_the_same_every_time() -> None:
    assert catalog(T0) == catalog(T0)
    later = datetime(2027, 1, 1, tzinfo=UTC)
    assert [{**d, "updated_at": T0} for d in catalog(later)] == catalog(T0)


def test_names_cuisines_and_dishes_fit_together() -> None:
    assert len(NAMES) == len(CUISINES)
    assert all(len(names) * len(CUISINES) == RESTAURANTS for names in NAMES.values())
    documents = catalog(T0)
    assert len({d["name"] for d in documents}) == RESTAURANTS
    dish_ids = [dish["dish_id"] for d in documents for dish in d["dishes"]]
    assert len(set(dish_ids)) == len(dish_ids)
    for document in documents:
        menu = {name: base for name, _, base in CUISINES[document["cuisine"]]}
        assert DISHES[0] <= len(document["dishes"]) <= DISHES[1]
        for dish in document["dishes"]:
            assert dish["dish_id"].startswith(document["restaurant_id"] + "-")
            # Within 10% under and 20% over the usual price, to the 5 baht.
            assert dish["price"] % 500 == 0
            usual = menu[dish["name"]] * 100
            assert usual * 0.9 - 250 <= dish["price"] <= usual * 1.2 + 250
