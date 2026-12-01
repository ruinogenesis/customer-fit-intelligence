"""The rules service (T501): Pub/Sub pushes each new score entry here, and
each change to an order (T506); Cloud Scheduler calls the daily sweep
(T505), the dispatcher (T504) and the sandbox courier (T604).

It runs as its own private Cloud Run service, cfi-rules, from the API's
image (APP_MODULE in the Dockerfile). Cloud Run lets in only the push
subscriptions' and the sweep's service accounts, so this app checks no
tokens itself. Two subscriptions push here from the topic every saved
document goes to, each filtered on the messages' collection attribute
(cfi_api.export): raw-changes-rules takes the score entries, and
raw-changes-orders the orders.

POST /push takes Pub/Sub's push envelope, whose data is one row of
raw.changes:

- a score entry: the engine decides (cfi_api.engine), then 204. If deciding
  fails, 500, and Pub/Sub sends it again: deciding again logs nothing twice.
- an order with an issue on it: the engine decides on the issue
  (decide_on_issue: Service recovery), then 204, or 500 as for a score entry.
  An order with none: 204, nothing read.
- any other document: 204, nothing done.
- anything that is not such a message: 204, logged as an error, and dropped,
  since sending it again could never make it one.

POST /sweep runs the daily sweep (T505; cfi_api.engine.sweep): Cloud
Scheduler calls it each morning as its own service account, which Cloud Run
lets in too. 200 with {"decided": n}; if sweeping fails, 500, and Scheduler
tries again: sweeping again logs nothing twice.

POST /dispatch sends what is due (T504; cfi_api.engine.dispatch): Cloud
Scheduler calls it every minute, as the same account. 200 with
{"sent": n, "withheld": m}; if it fails, 500, and the next minute's call
picks up what is left: an action is sent at most once.

POST /deliver delivers the sandbox orders that are due (T604;
cfi_api.deliveries.deliver_due): Cloud Scheduler calls it every minute, as
the same account. Each one's order_delivered is scored here, as POST
/events scores it, so this service loads the live model as the API does
(MODEL_PATH, or REGISTRY "gcs"). 200 with {"delivered": n}; one that cannot
be scored yet (no model, or too busy) stays due for the next minute.

Every decision goes on to BigQuery as the API's documents do (T507,
cfi_api.export): with TOPIC set, the store writes its outbox entry with it,
and the service publishes it once logged. One Pub/Sub could not take stays
in the outbox, and goes with a later decision or the next sweep, or with
the API's own leftovers.

Settings, as the API's (cfi_api.app): STORE ("memory" or "firestore"),
PROJECT, TOPIC (unset: nothing is exported), HISTORY ("bigquery", or
None: the sweep reads no features.daily, so Lovemark advocacy decides
nothing), and MODEL_PATH with MODEL_VERSION or REGISTRY (unset: /deliver
leaves everything due), from CFI_* environment variables or config.
"""

import base64
import binascii
import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from flask import Flask, current_app, request

from cfi_api.deliveries import deliver_due
from cfi_api.engine import (
    DELIVERED,
    WITHHELD,
    Automations,
    Scoring,
    decide,
    decide_on_issue,
    dispatch,
    sweep,
)
from cfi_api.export import action_entry, export_all
from cfi_api.runtime import (
    load_model,
    make_history,
    make_models,
    make_publisher,
    make_store,
)

logger = logging.getLogger(__name__)

DEFAULTS: dict[str, Any] = {
    "STORE": "memory",
    "PROJECT": None,
    "TOPIC": None,
    "HISTORY": None,
    "MODEL_PATH": None,
    "MODEL_VERSION": None,
    "REGISTRY": None,
}


class NotAChange(ValueError):
    """The push is not a Pub/Sub message holding a row of raw.changes, or its
    document is not what its path says."""


def change(envelope: Any) -> dict[str, Any]:
    """The row of raw.changes inside a push envelope. Raises NotAChange."""
    try:
        data = base64.b64decode(envelope["message"]["data"], validate=True)
        row = json.loads(data)
        if not isinstance(row, dict) or not isinstance(row.get("collection"), str):
            raise NotAChange("no collection")
        return row
    except (TypeError, KeyError, ValueError, binascii.Error) as err:
        raise NotAChange(str(err)) from err


def scoring(row: Mapping[str, Any]) -> Scoring:
    """The score entry in a raw.changes row. Raises NotAChange."""
    try:
        parts = row["path"].split("/")
        if len(parts) != 4 or parts[0] != "customers" or parts[2] != "scores":
            raise NotAChange(f"not a score entry's path: {row['path']!r}")
        entry = json.loads(row["document"])
        return Scoring(customer_id=parts[1], event_id=parts[3], entry=entry)
    except (TypeError, KeyError, ValueError, AttributeError) as err:
        raise NotAChange(str(err)) from err


def order(row: Mapping[str, Any]) -> dict[str, Any]:
    """The order in a raw.changes row, as saved. Raises NotAChange."""
    try:
        parts = row["path"].split("/")
        if len(parts) != 2 or parts[0] != "orders":
            raise NotAChange(f"not an order's path: {row['path']!r}")
        found = json.loads(row["document"])
        if not isinstance(found, dict) or not isinstance(found.get("issues"), list):
            raise NotAChange("an order with no list of issues")
        return found
    except (TypeError, KeyError, ValueError, AttributeError) as err:
        raise NotAChange(str(err)) from err


def push() -> tuple[str, int]:
    try:
        row = change(request.get_json(silent=True))
        if row["collection"] == "scores":
            new: Scoring | dict[str, Any] = scoring(row)
        elif row["collection"] == "orders":
            new = order(row)
        else:
            return "", 204
    except NotAChange as err:
        logger.error("Dropped a push that is not a change message: %s", err)
        return "", 204
    store: Automations = current_app.extensions["cfi_store"]
    now = datetime.now(UTC)
    if isinstance(new, Scoring):
        _logged(decide(store, new, now), now)
    elif new["issues"]:
        _logged(decide_on_issue(store, new, now), now)
    return "", 204


def sweep_now() -> tuple[dict[str, int], int]:
    store: Automations = current_app.extensions["cfi_store"]
    now = datetime.now(UTC)
    decided = sweep(store, now, current_app.extensions["cfi_history"])
    _logged(decided, now, leftovers=True)
    logger.info("The daily sweep decided %d", len(decided))
    return {"decided": len(decided)}, 200


def dispatch_now() -> tuple[dict[str, int], int]:
    store: Automations = current_app.extensions["cfi_store"]
    now = datetime.now(UTC)
    done = dispatch(store, now)
    publisher = current_app.extensions["cfi_publisher"]
    if publisher is not None and done:
        entries = [action_entry(action) for action in done]
        export_all(current_app.extensions["cfi_store"], publisher, entries, now)
    for action in done:
        logger.info(
            "%s %s for %s (%s)",
            action["rule_id"],
            action["outcome"],
            action["customer_id"],
            action["channel"],
        )
    outcomes = [action["outcome"] for action in done]
    return {
        "sent": outcomes.count(DELIVERED),
        "withheld": outcomes.count(WITHHELD),
    }, 200


def deliver_now() -> tuple[dict[str, int], int]:
    store = current_app.extensions["cfi_store"]
    delivered = deliver_due(store, datetime.now(UTC))
    if delivered:
        logger.info("The sandbox courier delivered %d", delivered)
    return {"delivered": delivered}, 200


def _logged(
    decided: list[dict[str, Any]], now: datetime, *, leftovers: bool = False
) -> None:
    """Log and export the decisions just made; the sweep sends any leftovers
    even when it decided nothing."""
    publisher = current_app.extensions["cfi_publisher"]
    if publisher is not None and (decided or leftovers):
        entries = [action_entry(action) for action in decided]
        export_all(current_app.extensions["cfi_store"], publisher, entries, now)
    for action in decided:
        logger.info(
            "%s decided for %s (%s, %s)",
            action["rule_id"],
            action["customer_id"],
            action["arm"],
            "dry run" if action["dry_run"] else action["channel"],
        )


def create_rules_app(config: Mapping[str, Any] | None = None) -> Flask:
    """A new rules service: DEFAULTS, then CFI_* environment variables, then
    config. Raises ValueError for an unknown store or history, or a topic
    without a project."""
    # Decisions are logged at INFO; gunicorn sets up only its own loggers.
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    app = Flask(__name__, static_folder=None)
    app.config.update(DEFAULTS)
    app.config.from_prefixed_env("CFI")
    app.config.update(config or {})
    publisher = make_publisher(app.config["TOPIC"], app.config["PROJECT"])
    app.extensions["cfi_publisher"] = publisher
    app.extensions["cfi_store"] = make_store(
        app.config["STORE"], app.config["PROJECT"], outbox=publisher is not None
    )
    app.extensions["cfi_history"] = make_history(
        app.config["HISTORY"], app.config["PROJECT"]
    )
    # The live model, as the API's, to score what the courier delivers (T604).
    app.extensions["cfi_model"] = load_model(
        app.config["MODEL_PATH"], app.config["MODEL_VERSION"]
    )
    if app.config["REGISTRY"] is not None and app.extensions["cfi_model"]:
        raise ValueError("set MODEL_PATH or REGISTRY, not both")
    app.extensions["cfi_models"] = make_models(
        app.config["REGISTRY"], app.config["PROJECT"]
    )
    app.add_url_rule("/push", "push", push, methods=["POST"])
    app.add_url_rule("/sweep", "sweep", sweep_now, methods=["POST"])
    app.add_url_rule("/dispatch", "dispatch", dispatch_now, methods=["POST"])
    app.add_url_rule("/deliver", "deliver", deliver_now, methods=["POST"])
    return app
