"""The ordering app's restaurants and menus (T602), for admins:

    python -m cfi_api.restaurants --project P seed
    python -m cfi_api.restaurants --project P list

seed writes the simulated catalog (fitcore.sim_catalog: rest-00 to rest-39,
the simulator's own restaurant ids), over whatever is there, so running it
again is safe. list shows every restaurant, open or not. The app reads the
open ones with GET /catalog (cfi_api.catalog).
"""

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from fitcore.sim_catalog import catalog


class Restaurants(Protocol):
    def list_restaurants(self) -> list[dict[str, Any]]: ...

    def put_restaurant(self, document: dict[str, Any]) -> None: ...


def seed(store: Restaurants, now: datetime) -> list[dict[str, Any]]:
    """Write every simulated restaurant; the documents written."""
    documents = catalog(now)
    for document in documents:
        store.put_restaurant(document)
    return documents


def show(restaurants: list[dict[str, Any]]) -> None:
    for r in restaurants:
        state = "open" if r["open"] else "closed"
        dishes = len(r["dishes"])
        print(
            f"  {r['restaurant_id']:<8} {r['name']:<24} {r['cuisine']:<20} "
            f"{dishes:>2} dish{'' if dishes == 1 else 'es'}  {state}"
        )


def main(argv: Sequence[str] | None = None, *, store: Restaurants | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m cfi_api.restaurants",
        description="The ordering app's restaurants and menus (T602).",
    )
    parser.add_argument("--project", help="the Google Cloud project")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed", help="write the simulated catalog, over what is there")
    commands.add_parser("list", help="every restaurant, by name")
    args = parser.parse_args(argv)

    if store is None:
        if not args.project:
            print("Give --project, the project with the catalog.", file=sys.stderr)
            return 2
        from google.cloud import firestore

        from cfi_api.firestore_store import FirestoreStore

        store = FirestoreStore(firestore.Client(project=args.project))

    if args.command == "seed":
        written = seed(store, datetime.now(UTC))
        dishes = sum(len(r["dishes"]) for r in written)
        print(f"Wrote {len(written)} restaurants, with {dishes} dishes.")
    else:
        found = store.list_restaurants()
        if not found:
            print("No restaurants yet: run seed.")
        show(found)
    return 0


if __name__ == "__main__":
    sys.exit(main())
