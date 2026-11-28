"""T507: a rule's uplift, treatment against holdout, with a 95% interval.

The intervals are checked against Newcombe's own worked examples. The SQL in
bigquery/experiments.sql runs on the DuckDB stand-in for BigQuery
(bigquery_on_duckdb) over simulated events and the rules' decisions on them,
exported as the rules service exports them, and is compared with the same
outcomes read in Python. GET /experiments/{rule_id} and the uplift command
read it through BigQueryHistory, as on Cloud Run.
"""

import json
import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import duckdb
import pytest
from bigquery_on_duckdb import MODEL, DuckDBClient, stand_in
from fitcore.sim_events import simulate_events
from fitcore.sim_orders import START

from cfi_api import create_app, rules
from cfi_api.engine import decide, decide_on_issue, moment
from cfi_api.experiments import newcombe, report, wilson
from cfi_api.export import MemoryPublisher
from cfi_api.history import ArmCounts, BigQueryHistory
from cfi_api.rules_service import order, scoring
from cfi_api.store import MemoryStore

API = "/api/v1"
SEED, CUSTOMERS, DAYS = 507, 40, 45.0
HORIZON = START + timedelta(days=40)  # some windows still open
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
Outcome = tuple[str, datetime, bool | None, bool | None]


# --- The interval (Newcombe 1998, Statistics in Medicine 17:873) ---


def test_the_intervals_match_newcombes_examples() -> None:
    low, high = wilson(81, 263)
    assert (round(low, 4), round(high, 4)) == (0.2553, 0.3662)
    for (k1, n1, k2, n2), want in [
        ((56, 70, 48, 80), (0.2, 0.0524, 0.3339)),
        ((9, 10, 3, 10), (0.6, 0.1705, 0.8090)),
        ((5, 56, 0, 29), (0.0893, -0.0381, 0.1926)),
    ]:
        found = newcombe(k1, n1, k2, n2)
        assert found is not None
        assert tuple(round(x, 4) for x in found) == want


def test_an_interval_stays_inside_minus_one_to_one_and_needs_both_arms() -> None:
    found = newcombe(5, 5, 0, 5)
    assert found is not None
    assert -1 <= found.low < found.difference == 1 and found.high <= 1
    assert newcombe(3, 4, 0, 0) is None


def test_the_report_has_each_mode_then_each_outcome() -> None:
    arms = [
        ArmCounts(False, "treatment", 10, 8, 4, 8, 2),
        ArmCounts(True, "treatment", 20, 20, 10, 15, 3),
        ArmCounts(True, "holdout", 18, 0, 0, 0, 0),
    ]
    found = report(arms)
    assert [(r["dry_run"], r["outcome"]) for r in found] == [
        (True, "reorder_14d"),
        (True, "churn_30d"),
        (False, "reorder_14d"),
        (False, "churn_30d"),
    ]
    assert found[0]["treatment"] == {"customers": 20, "known": 20, "rate": 0.5}
    assert found[0]["holdout"] == {"customers": 18, "known": 0, "rate": None}
    assert found[0]["uplift"] is None  # nothing known in the holdout yet
    assert found[3]["holdout"] == {"customers": 0, "known": 0, "rate": None}
    assert report([]) == []


# --- experiments.outcomes, on the stand-in ---


def _clean_app() -> Any:
    with pytest.MonkeyPatch.context() as env:
        for name in [name for name in os.environ if name.startswith("CFI_")]:
            env.delenv(name)
        return create_app({"MODEL_PATH": str(MODEL), "MODEL_VERSION": "t112-sim"})


@pytest.fixture(scope="module")
def decided() -> tuple[list[dict[str, Any]], MemoryStore]:
    """raw.changes after simulated events and the rules' decisions on them,
    each decided a minute after what it decided on; and the store."""
    app = _clean_app()
    store = app.extensions["cfi_store"] = MemoryStore(outbox=True)
    publisher = app.extensions["cfi_publisher"] = MemoryPublisher()
    rules.seed(store, START)
    for rule_id in ("fee-sensitivity", "service-recovery", "fad-protection"):
        store.set_rule_status(rule_id, "dry_run", START)
    path = "rules/fee-sensitivity"  # fires on most consenting orders
    loose = {"quadrant": "lovemark", "min_fee_drag": 0.0}
    store.documents[path] = {**store.documents[path], "condition": loose}
    client = app.test_client()
    read = 0
    for event in simulate_events(CUSTOMERS, SEED, DAYS, consent=True):
        assert client.post(f"{API}/events", json=event).status_code == 201
        for message in publisher.sent[read:]:
            row = json.loads(message)
            if row["collection"] == "scores":
                new = scoring(row)
                decide(store, new, moment(new.entry["at"]) + timedelta(minutes=1))
            elif row["collection"] == "orders":
                found = order(row)
                if found["issues"]:
                    at = max(moment(issue["at"]) for issue in found["issues"])
                    decide_on_issue(store, found, at + timedelta(minutes=1))
        read = len(publisher.sent)
    # The API sends old outbox entries as leftovers; the rest are sent here.
    waiting = [m for entry in store.outbox.values() for m in entry.messages]
    return [json.loads(m) for m in [*publisher.sent, *waiting]], store


@pytest.fixture(scope="module")
def db(
    decided: tuple[list[dict[str, Any]], MemoryStore],
) -> Iterator[duckdb.DuckDBPyConnection]:
    connection = stand_in(decided[0], "experiments.sql")
    yield connection
    connection.close()


def expected(store: MemoryStore, horizon: datetime) -> dict[tuple[Any, ...], Outcome]:
    """experiments.outcomes at horizon, read from the store in Python."""
    first: dict[tuple[Any, ...], dict[str, Any]] = {}
    for path, action in sorted(store.documents.items()):
        if not path.startswith("actions/"):
            continue
        key = (action["rule_id"], action["customer_id"], action["dry_run"])
        rank = (action["decided_at"], action["action_id"])
        if key not in first or rank < (
            first[key]["decided_at"],
            first[key]["action_id"],
        ):
            first[key] = action
    placed: dict[str, list[datetime]] = {}
    for path, doc in store.documents.items():
        if path.startswith("orders/"):
            placed.setdefault(doc["customer_id"], []).append(doc["placed_at"])
    found = {}
    for key, action in first.items():
        trigger = action["trigger_at"]
        if trigger > horizon:
            continue
        after = [t for t in placed.get(key[1], []) if trigger < t <= horizon]
        following = min(after, default=None)
        reorder = churn = None
        if following is not None and following <= trigger + timedelta(days=14):
            reorder = True
        elif trigger + timedelta(days=14) <= horizon:
            reorder = False
        if following is not None and following <= trigger + timedelta(days=30):
            churn = False
        elif trigger + timedelta(days=30) <= horizon:
            churn = True
        found[key] = (action["arm"], trigger, reorder, churn)
    return found


def test_each_customers_first_decision_is_joined_to_what_followed(
    db: duckdb.DuckDBPyConnection, decided: tuple[list[dict[str, Any]], MemoryStore]
) -> None:
    # Times as microseconds: DuckDB hands time zones to Python through pytz.
    rows = db.execute(
        "SELECT rule_id, customer_id, dry_run, arm, epoch_us(trigger_at), "
        "reorder_14d, churn_30d FROM experiments.outcomes(?)",
        [HORIZON],
    ).fetchall()
    found = {(r, c, d): (a, t, re, ch) for r, c, d, a, t, re, ch in rows}
    want = expected(decided[1], HORIZON)
    assert found == {
        key: (arm, (trigger - EPOCH) // timedelta(microseconds=1), reorder, churn)
        for key, (arm, trigger, reorder, churn) in want.items()
    }
    # The data covers what the SQL must handle: both arms of two rules,
    # windows closed both ways and still open.
    assert {(key[0], value[0]) for key, value in want.items()} >= {
        ("fee-sensitivity", "treatment"),
        ("fee-sensitivity", "holdout"),
        ("service-recovery", "treatment"),
        ("service-recovery", "holdout"),
    }
    assert {value[2] for value in want.values()} == {True, False, None}
    assert {value[3] for value in want.values()} == {True, False, None}


def test_the_counts_by_arm_come_through_bigquery_history(
    db: duckdb.DuckDBPyConnection, decided: tuple[list[dict[str, Any]], MemoryStore]
) -> None:
    bigquery = DuckDBClient(db)
    found = BigQueryHistory(bigquery).experiment("fee-sensitivity", HORIZON)
    want = [
        o for k, o in expected(decided[1], HORIZON).items() if k[0] == "fee-sensitivity"
    ]
    for counts in found:
        mine = [o for o in want if o[0] == counts.arm]
        assert counts.dry_run is True
        assert counts.customers == len(mine)
        assert counts.reorder_known == sum(o[2] is not None for o in mine)
        assert counts.reordered == sum(o[2] is True for o in mine)
        assert counts.churn_known == sum(o[3] is not None for o in mine)
        assert counts.churned == sum(o[3] is True for o in mine)
    assert [c.arm for c in found] == ["treatment", "holdout"]
    assert set(bigquery.types) == {"STRING", "TIMESTAMP"}


# --- GET /experiments/{rule_id} and the uplift command ---


def test_the_endpoint_gives_each_arm_and_the_uplift(
    db: duckdb.DuckDBPyConnection, decided: tuple[list[dict[str, Any]], MemoryStore]
) -> None:
    app = _clean_app()
    app.extensions["cfi_store"] = decided[1]
    app.extensions["cfi_history"] = BigQueryHistory(DuckDBClient(db))
    client = app.test_client()
    answer = client.get(f"{API}/experiments/service-recovery")
    assert answer.status_code == 200
    body = answer.get_json()
    assert body["rule_id"] == "service-recovery"
    assert [(r["dry_run"], r["outcome"]) for r in body["results"]] == [
        (True, "reorder_14d"),
        (True, "churn_30d"),
    ]
    for result in body["results"]:
        t, h = result["treatment"], result["holdout"]
        assert t["known"] == t["customers"] and h["known"] == h["customers"]  # all past
        assert result["uplift"] == pytest.approx(t["rate"] - h["rate"])
        assert result["low"] <= result["uplift"] <= result["high"]
    assert client.get(f"{API}/experiments/win-back").get_json()["results"] == []
    assert client.get(f"{API}/experiments/nothing").status_code == 404
    app.extensions["cfi_history"] = None
    assert client.get(f"{API}/experiments/service-recovery").status_code == 503


def test_the_uplift_command_prints_the_same_report(
    db: duckdb.DuckDBPyConnection,
    decided: tuple[list[dict[str, Any]], MemoryStore],
    capsys: pytest.CaptureFixture[str],
) -> None:
    history = BigQueryHistory(DuckDBClient(db))
    store = decided[1]
    assert rules.main(["uplift", "service-recovery"], store=store, history=history) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("service-recovery, as known at ")
    assert lines[1].startswith("  dry run: ") and " in holdout" in lines[1]
    assert lines[2].startswith("    reorder_14d  treatment ")
    assert "; uplift " in lines[2] and "(95%: " in lines[2]
    assert lines[3].startswith("    churn_30d    treatment ")
    one = [ArmCounts(True, "treatment", 1, 1, 1, 1, 0)]
    rules.show_uplift("fee-sensitivity", one, datetime(2026, 11, 29, tzinfo=UTC))
    assert "  dry run: 1 customer in treatment, 0 in holdout" in capsys.readouterr().out
    assert rules.main(["uplift", "win-back"], store=store, history=history) == 0
    assert "no decisions in BigQuery yet" in capsys.readouterr().out
    assert rules.main(["uplift", "nothing"], store=store, history=history) == 1
    assert "Refused" in capsys.readouterr().err
