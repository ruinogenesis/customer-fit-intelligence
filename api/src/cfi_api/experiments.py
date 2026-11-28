"""GET /experiments/{rule_id} (T507): a rule's uplift, treatment against
holdout, with a 95% interval.

BigQuery's experiments.outcomes (bigquery/experiments.sql) joins each
customer's first decision of the rule to what followed it: reorder_14d and
churn_30d, counted from when what the rule decided on happened. The arms
are drawn per customer (cfi_api.engine.arm), so each customer counts once.
Uplift is the treatment's rate less the holdout's, in each mode: dry-run
decisions send nothing, so there the arms should differ only by chance,
and every interval should cover 0.

The interval is Newcombe's hybrid score interval for a difference of two
proportions (method 10, Statistics in Medicine 17:873, 1998), built from
each arm's Wilson interval: unlike the plain normal one, it stays inside
[-1, 1] and holds up with small arms and rates near 0 or 1.
"""

from datetime import UTC, datetime
from math import sqrt
from typing import Any, NamedTuple

from flask import abort
from flask.views import MethodView
from flask_smorest import Blueprint
from marshmallow import Schema, fields

from cfi_api.access import ACCESS
from cfi_api.customers import NOT_STAFF, UNSIGNED
from cfi_api.errors import ErrorSchema
from cfi_api.history import ArmCounts
from cfi_api.matrix import NO_HISTORY
from cfi_api.runtime import history, store

blp = Blueprint("experiments", __name__, description="Uplift of each rule")

# The 97.5th percentile of the standard normal: a two-sided 95% interval.
Z = 1.959963984540054
OUTCOMES = ("reorder_14d", "churn_30d")
TREATMENT, HOLDOUT = "treatment", "holdout"


def wilson(k: int, n: int) -> tuple[float, float]:
    """The Wilson score interval for k successes in n trials (n > 0)."""
    p = k / n
    scale = 1 + Z * Z / n
    centre = (p + Z * Z / (2 * n)) / scale
    half = Z * sqrt(p * (1 - p) / n + Z * Z / (4 * n * n)) / scale
    return centre - half, centre + half


class Uplift(NamedTuple):
    """A difference of two rates, with its 95% interval."""

    difference: float
    low: float
    high: float


def newcombe(k1: int, n1: int, k2: int, n2: int) -> Uplift | None:
    """k1/n1 less k2/n2, with Newcombe's hybrid score interval; None when
    either arm has no known outcome."""
    if n1 == 0 or n2 == 0:
        return None
    p1, p2 = k1 / n1, k2 / n2
    (l1, u1), (l2, u2) = wilson(k1, n1), wilson(k2, n2)
    difference = p1 - p2
    return Uplift(
        difference,
        difference - sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2),
        difference + sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2),
    )


def _arm(counts: ArmCounts | None, outcome: str) -> dict[str, Any]:
    if counts is None:
        return {"customers": 0, "known": 0, "rate": None}
    known, true = (
        (counts.reorder_known, counts.reordered)
        if outcome == "reorder_14d"
        else (counts.churn_known, counts.churned)
    )
    return {
        "customers": counts.customers,
        "known": known,
        "rate": true / known if known else None,
    }


def report(arms: list[ArmCounts]) -> list[dict[str, Any]]:
    """For each mode the rule has decided in (dry runs first) and each
    outcome: both arms and the uplift, treatment less holdout."""
    found = []
    for dry_run in sorted({counts.dry_run for counts in arms}, reverse=True):
        by_arm = {c.arm: c for c in arms if c.dry_run == dry_run}
        for outcome in OUTCOMES:
            treatment = _arm(by_arm.get(TREATMENT), outcome)
            holdout = _arm(by_arm.get(HOLDOUT), outcome)
            t, h = by_arm.get(TREATMENT), by_arm.get(HOLDOUT)
            uplift = None
            if t is not None and h is not None:
                true = (
                    (t.reordered, h.reordered)
                    if outcome == "reorder_14d"
                    else (t.churned, h.churned)
                )
                uplift = newcombe(
                    true[0], treatment["known"], true[1], holdout["known"]
                )
            found.append(
                {
                    "dry_run": dry_run,
                    "outcome": outcome,
                    "treatment": treatment,
                    "holdout": holdout,
                    "uplift": None if uplift is None else uplift.difference,
                    "low": None if uplift is None else uplift.low,
                    "high": None if uplift is None else uplift.high,
                }
            )
    return found


class ArmSchema(Schema):
    customers = fields.Integer(
        required=True,
        metadata={"description": "Customers the rule decided for, each once"},
    )
    known = fields.Integer(
        required=True,
        metadata={"description": "Of those, how many have this outcome known now"},
    )
    rate = fields.Float(
        required=True,
        allow_none=True,
        metadata={"description": "Share of the known that came true; null: none"},
    )


class ResultSchema(Schema):
    dry_run = fields.Boolean(
        required=True,
        metadata={"description": "True: decisions that sent nothing (an A/A check)"},
    )
    outcome = fields.String(
        required=True,
        metadata={"description": "reorder_14d or churn_30d (bigquery/experiments.sql)"},
    )
    treatment = fields.Nested(ArmSchema, required=True)
    holdout = fields.Nested(ArmSchema, required=True)
    uplift = fields.Float(
        required=True,
        allow_none=True,
        metadata={
            "description": "Treatment's rate less holdout's: good for reorder_14d "
            "above 0, for churn_30d below; null until both arms have one known"
        },
    )
    low = fields.Float(
        required=True,
        allow_none=True,
        metadata={"description": "95% interval (Newcombe), its low end"},
    )
    high = fields.Float(
        required=True,
        allow_none=True,
        metadata={"description": "95% interval (Newcombe), its high end"},
    )


class ExperimentSchema(Schema):
    rule_id = fields.String(required=True)
    measured_at = fields.DateTime(
        required=True, metadata={"description": "Outcomes as known at this time"}
    )
    results = fields.List(
        fields.Nested(ResultSchema),
        required=True,
        metadata={
            "description": "Per mode (dry runs first), then reorder_14d and "
            "churn_30d; empty before the rule's first decision"
        },
    )


def experiment(rule_id: str, now: datetime) -> dict[str, Any]:
    """rule_id's report as known at now. Aborts 404 for an unknown rule and
    503 without history."""
    if rule_id not in {rule["rule_id"] for rule in store().list_rules()}:
        abort(404, description=f"There is no rule {rule_id!r}.")
    reader = history()
    if reader is None:
        abort(503, description=f"{NO_HISTORY}, so it measures no uplift.")
    return {
        "rule_id": rule_id,
        "measured_at": now,
        "results": report(reader.experiment(rule_id, now)),
    }


@blp.route("/experiments/<rule_id>")
class Experiment(MethodView):
    @blp.response(200, ExperimentSchema)
    @blp.alt_response(401, schema=ErrorSchema, description=UNSIGNED)
    @blp.alt_response(403, schema=ErrorSchema, description=NOT_STAFF)
    @blp.alt_response(404, schema=ErrorSchema, description="No such rule")
    @blp.alt_response(503, schema=ErrorSchema, description=NO_HISTORY)
    @blp.doc(security=ACCESS["experiments.Experiment", "GET"].security)
    def get(self, rule_id: str) -> Any:
        """A rule's uplift on reorder_14d and churn_30d, with 95% intervals."""
        return experiment(rule_id, datetime.now(UTC))
