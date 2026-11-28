"""The rules engine (T501): which rules fire on a new scoring, and their decisions.

The rules service (cfi_api.rules_service) hands decide() every new score
entry. Each rule that is not off and has its logic here (LOGIC) is asked
whether it fires; the numbers it fires on come from its condition map, over
the logic's own defaults. Each rule that fires is logged to
actions/{action_id} with the customer's arm for it (T503, folded into T501):
a stable hash of rule and customer puts the rule's holdout_share of
customers in the holdout, where the decision is logged and nothing is done.

Before a decision is logged, the guardrails (T502) check it, in this order;
the settings they share live in settings/automations (Guardrails, with
defaults when it is missing):

1. The global kill switch: with enabled false, no rule decides anything.
2. The rule's own kill switch: status off.
3. Consent (T610): a marketing rule decides only for a customer who holds
   marketing consent now. Service rules need none.
4. The frequency cap: at most cap_actions marketing decisions per customer
   over the last cap_days days, both arms counted, so the arms stay alike.
   Service rules are exempt.
5. The daily budget: each decision costs what it would spend (a voucher's
   value; 0 for a message). Only the treatment arm spends, but once a cost
   would take the local day past daily_budget, the rule decides for neither
   arm until the next day. The store counts the spend in the decision's own
   transaction, so two decisions at once cannot overspend.

A decision a guardrail stops logs nothing, only a "held back" line. Quiet
hours do not stop a decision: a marketing decision made during them gets a
send_at at their end, and the channels (T504) send nothing before it.
Service decisions go at once.

A rule in dry_run logs what it would do and nothing more. One in test or
live acts (T504): the dispatcher (dispatch, called every minute) sends each
treatment decision once its send_at comes, and never a holdout one. It
checks again first: automations still on, the rule still acting, and for a
marketing rule consent still given; a decision that fails is withheld. Only
the in-app channel can send yet (READY_CHANNELS), so a rule whose channel
cannot is refused test and live (refusal): push (T611), email (T612) and
vouchers and credits (T613) come with the ordering app.

Each decision records trigger_at (T507): when what it decided on happened,
the scored or reported event's own time, or the sweep's. Uplift counts its
outcome windows from there (bigquery/experiments.sql), so simulated history,
whose events keep their own dates, measures as real history does.

A rule decides at most once per order. An order is scored again as it is
delivered and rated, and Pub/Sub may send one scoring twice; action_id is
the rule and the order, so neither logs a second decision. A rule about a
streak of orders (Brand → Lovemark) names the streak's first order, so it
decides once per streak.

Rules that look back read the customer's History: their orders, newest
placed first, each with its latest scoring, read only as far as they ask.

An order_issue changes no score, so it brings no scoring: the rules that
fire on one (ON_ISSUE, so far Service recovery) are asked when the order's
document changes with an issue on it (decide_on_issue).

Some rules fire on what has not happened, which no scoring brings: the
daily sweep (T505) asks those (SWEEPS) which customers they fire for, and
puts each through the same guardrails. Win-back fires for a customer with
no order for 14 days; its decision is about their latest order, so it
decides once per quiet spell however many sweeps see them. Lovemark
advocacy (T506) reads BigQuery's features.daily for customers who have
been Lovemarks for 30 days, and decides once per Lovemark spell.
"""

import hashlib
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from fitcore.documents import check

from cfi_api.history import Spell
from cfi_api.store import OverBudget, Page

logger = logging.getLogger(__name__)

OFF = "off"
DRY_RUN = "dry_run"
ACTING = frozenset({"test", "live"})
MARKETING = "marketing"
TREATMENT, HOLDOUT = "treatment", "holdout"
DELIVERED, WITHHELD = "delivered", "withheld"

# The channels that can send now (T504). The others come with the ordering
# app, in these tasks.
READY_CHANNELS = frozenset({"in_app"})
COMING = {"push": "T611", "email": "T612", "voucher": "T613"}

# Each rule's channel, as its logic fires (test_engine holds them to it).
RULE_CHANNELS: dict[str, str] = {
    "fee-sensitivity": "voucher",
    "brand-to-lovemark": "in_app",
    "fad-protection": "in_app",
    "service-recovery": "voucher",
    "win-back": "voucher",
    "lovemark-advocacy": "push",
}

# The message each in-app rule sends; the app holds each one's words.
MESSAGES = {
    "brand-to-lovemark": "personal-touch",
    "fad-protection": "reliable-restaurants",
}
BRAND, FAD = "brand", "fad"
HIGH_RESPECT = frozenset({"lovemark", "brand"})  # the quadrants above Respect's line


@dataclass(frozen=True)
class Scoring:
    """One new score entry: customers/{customer_id}/scores/{event_id}."""

    customer_id: str
    event_id: str
    entry: Mapping[str, Any]  # the score entry, as saved (fitcore.documents)


@dataclass(frozen=True)
class Fire:
    """A rule's decision to act, the channel it would act through, and the
    order the decision is about when that is not the scored one (None)."""

    channel: str
    order_id: str | None = None


# A rule's logic: the scoring, the rule's numbers and the customer's history
# in, a Fire or None out. The history is read only if the logic asks.
Logic = Callable[[Scoring, Mapping[str, Any], "History"], Fire | None]


def numbers(given: Mapping[str, Any], defaults: Mapping[str, Any]) -> dict[str, Any]:
    """A rule's numbers: its condition or action map over the logic's defaults.

    Raises ValueError for a name the logic does not know, so a typo is
    refused instead of ignored.
    """
    unknown = set(given) - set(defaults)
    if unknown:
        raise ValueError(f"unknown {sorted(unknown)}; known {sorted(defaults)}")
    return {**defaults, **given}


FEE_SENSITIVITY = {"quadrant": "product", "min_fee_drag": 0.05}


def fee_sensitivity(
    scoring: Scoring, condition: Mapping[str, Any], history: "History"
) -> Fire | None:
    """In the Product quadrant, with fees pulling fit down: a fee-free window.

    Fires when the order's quadrant is the condition's (product) and the fee
    load (x3) took at least min_fee_drag off fit, against an order exactly
    as expected (the scoring's exact split, T115). With the T112 model, fees
    one percentage point above what the customer expects take about 0.058.
    """
    rule = numbers(condition, FEE_SENSITIVITY)
    entry = scoring.entry
    drag = -entry["contributions"]["fit"]["x3"]
    if entry["quadrant"] == rule["quadrant"] and drag >= rule["min_fee_drag"]:
        return Fire("voucher")
    return None


BRAND_TO_LOVEMARK = {"orders": 3}


def brand_to_lovemark(
    scoring: Scoring, condition: Mapping[str, Any], history: "History"
) -> Fire | None:
    """Respect high and Love low for the customer's latest orders (orders of
    them, as placed): the scoring puts their newest order in the Brand
    quadrant, and the orders before it are there too. A personal touch, in
    the app.

    The decision is about the streak's first order, so the rule decides once
    per streak, however many more Brand orders follow; a customer who leaves
    Brand and comes back starts a new one.
    """
    rule = numbers(condition, BRAND_TO_LOVEMARK)
    orders = rule["orders"]
    if not isinstance(orders, int) or isinstance(orders, bool) or orders < 1:
        raise ValueError(f"orders must be a whole number, 1 or more; got {orders!r}")
    if scoring.entry["quadrant"] != BRAND or not history.newest(scoring):
        return None
    streak = [scoring.entry, *history.streak(BRAND, start=1)]
    if len(streak) < orders:
        return None
    return Fire("in_app", order_id=streak[-1]["order_id"])


FAD_PROTECTION: dict[str, Any] = {}


def fad_protection(
    scoring: Scoring, condition: Mapping[str, Any], history: "History"
) -> Fire | None:
    """Love high and Respect falling: the scoring puts the customer's newest
    order in the Fad quadrant, and the order before it had high Respect
    (Lovemark or Brand). Steer them to reliable restaurants, in the app; no
    discount.

    Once per order: only the newest order counts, so a late event for an
    older one changes nothing.
    """
    numbers(condition, FAD_PROTECTION)
    if scoring.entry["quadrant"] != FAD or not history.newest(scoring):
        return None
    previous = history.order(1)
    if previous is not None and previous["quadrant"] in HIGH_RESPECT:
        return Fire("in_app")
    return None


# A rule that fires on an order's issues: the order, as saved, and the
# rule's numbers in, a Fire or None out.
IssueLogic = Callable[[Mapping[str, Any], Mapping[str, Any]], Fire | None]

SERVICE_RECOVERY: dict[str, Any] = {}


def service_recovery(
    order: Mapping[str, Any], condition: Mapping[str, Any]
) -> Fire | None:
    """An order reports an issue (missing, wrong, cold or late): an apology
    and a credit, at once. A service rule, so it needs no marketing consent,
    and neither the frequency cap nor quiet hours hold it; the daily budget
    still counts it. Once per order: a second issue adds nothing.

    The design's other trigger, an order fidelity gap well below expected,
    waits for x4 to have a measure (fitcore.scoring).
    """
    numbers(condition, SERVICE_RECOVERY)
    return Fire("voucher") if order["issues"] else None


# Each rule that fires on an order's issues, by rule_id (T506).
ON_ISSUE: dict[str, IssueLogic] = {"service-recovery": service_recovery}

# Each rule with logic for a scoring, by rule_id; the daily sweep has its
# own (SWEEPS), and so do order issues (ON_ISSUE).
LOGIC: dict[str, Logic] = {
    "fee-sensitivity": fee_sensitivity,
    "brand-to-lovemark": brand_to_lovemark,
    "fad-protection": fad_protection,
}

# What each rule's action is worth, in satang, before its action map: a
# fee-free delivery is worth about a typical delivery fee; win-back's
# voucher and service recovery's credit are 50 baht. A rule not here sends
# messages, which cost nothing.
ACTIONS: dict[str, dict[str, int]] = {
    "fee-sensitivity": {"value": 4_000},
    "win-back": {"value": 5_000},
    "service-recovery": {"value": 5_000},
}


def cost(rule: Mapping[str, Any]) -> int:
    """What a decision of rule would spend: its action map's value over the
    default. Raises ValueError for an unknown name or a value that is not a
    whole number of satang, 0 or more."""
    value = numbers(rule["action"], ACTIONS.get(rule["rule_id"], {"value": 0}))
    worth = value["value"]
    if not isinstance(worth, int) or isinstance(worth, bool) or worth < 0:
        raise ValueError(f"value must be whole satang, 0 or more; got {worth!r}")
    return worth


# --- The guardrails' settings (T502) ---


@dataclass(frozen=True)
class Guardrails:
    """settings/automations: the guardrails every rule shares."""

    enabled: bool = True
    cap_actions: int = 2
    cap_days: int = 7
    quiet_start: str = "21:00"
    quiet_end: str = "08:00"
    time_zone: str = "Asia/Bangkok"
    daily_budget: int = 500_000  # satang: 5,000 baht

    @classmethod
    def from_document(cls, document: Mapping[str, Any] | None) -> "Guardrails":
        """The settings in document, or the defaults if there is none."""
        if document is None:
            return cls()
        cap, quiet = document["frequency_cap"], document["quiet_hours"]
        return cls(
            enabled=document["enabled"],
            cap_actions=cap["actions"],
            cap_days=cap["days"],
            quiet_start=quiet["start"],
            quiet_end=quiet["end"],
            time_zone=quiet["time_zone"],
            daily_budget=document["daily_budget"],
        )

    def document(self, now: datetime) -> dict[str, Any]:
        """These settings as settings/automations, checked."""
        document = {
            "enabled": self.enabled,
            "frequency_cap": {"actions": self.cap_actions, "days": self.cap_days},
            "quiet_hours": {
                "start": self.quiet_start,
                "end": self.quiet_end,
                "time_zone": self.time_zone,
            },
            "daily_budget": self.daily_budget,
            "updated_at": now,
        }
        check("settings", document)
        return document

    def local_day(self, now: datetime) -> str:
        """now's day where the customers are, YYYY-MM-DD: the budget's day."""
        return now.astimezone(ZoneInfo(self.time_zone)).date().isoformat()

    def quiet_until(self, now: datetime) -> datetime | None:
        """When the quiet hours now falls in end, or None outside them."""
        zone = ZoneInfo(self.time_zone)
        local = now.astimezone(zone)
        start, end, clock = (
            _clock(self.quiet_start),
            _clock(self.quiet_end),
            local.time(),
        )
        if start == end:
            return None  # no quiet hours
        inside = start <= clock < end if start < end else clock >= start or clock < end
        if not inside:
            return None
        day = local.date() if clock < end else local.date() + timedelta(days=1)
        return datetime.combine(day, end, tzinfo=zone).astimezone(UTC)


def _clock(text: str) -> time:
    hours, minutes = text.split(":")
    return time(int(hours), int(minutes))


def arm(rule_id: str, customer_id: str, holdout_share: float) -> str:
    """The customer's arm for the rule: always the same for the same pair.

    The pair hashes to a point in [0, 1); below holdout_share is the holdout.
    So lowering the share, as a rule going from test (0.5) to live (0.1) does,
    only moves holdout customers to treatment, never the other way.
    """
    digest = hashlib.sha256(f"{rule_id}\x00{customer_id}".encode()).digest()
    point = int.from_bytes(digest[:8], "big") / 2**64
    return HOLDOUT if point < holdout_share else TREATMENT


def moment(value: datetime | str) -> datetime:
    """A time from a stored document: a datetime, or ISO 8601 text as a row of
    raw.changes carries it (cfi_api.export)."""
    found = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if found.tzinfo is None:
        raise ValueError(f"a time with no time zone: {value!r}")
    return found


def action_id(rule_id: str, order_id: str) -> str:
    return f"{rule_id}--{order_id}"


def action_document(
    rule: Mapping[str, Any],
    customer_id: str,
    order_id: str,
    fire: Fire,
    worth: int,
    now: datetime,
    send_at: datetime,
    trigger_at: datetime,
) -> dict[str, Any]:
    """The document for actions/{action_id}, checked: a dry run unless the
    rule acts through a channel that can send. order_id is what the decision is about: the scored
    order, the latest order before a customer went quiet, or a Lovemark's
    spell. trigger_at is when what it decided on happened (T507)."""
    document = {
        "action_id": action_id(rule["rule_id"], order_id),
        "rule_id": rule["rule_id"],
        "customer_id": customer_id,
        "arm": arm(rule["rule_id"], customer_id, rule["holdout_share"]),
        "channel": fire.channel,
        "dry_run": rule["status"] == DRY_RUN or fire.channel not in READY_CHANNELS,
        "decided_at": now,
        "trigger_at": trigger_at,
        "cost": worth,
        "send_at": send_at,
        "outcome": None,
        "dispatched_at": None,
    }
    check("actions", document)
    return document


def consents(customer: Mapping[str, Any] | None) -> bool:
    """Whether a customer document holds marketing consent now (T610). A
    customer never asked has none: no field (saved before T610), or null."""
    consent = None if customer is None else customer.get("consent")
    return consent is not None and consent["marketing"] is True


class Automations(Protocol):
    """What the engine needs from a store."""

    def automation_settings(self) -> dict[str, Any] | None: ...

    def list_rules(self) -> list[dict[str, Any]]: ...

    def customer_document(self, customer_id: str) -> dict[str, Any] | None: ...

    def customer_actions(
        self, customer_id: str, since: datetime
    ) -> list[dict[str, Any]]: ...

    def quiet_customers(self, before: datetime) -> list[dict[str, Any]]: ...

    def list_orders(self, customer_id: str, *, limit: int, after: Any) -> Page: ...

    def list_scores(self, customer_id: str, *, limit: int, after: Any) -> Page: ...

    def due_actions(self, now: datetime, limit: int) -> list[dict[str, Any]]:
        """Up to limit treatment actions that are not dry runs, not sent or
        withheld yet, and due by now, soonest due first (T504)."""
        ...

    def dispatch_action(
        self,
        action_id: str,
        outcome: str,
        now: datetime,
        inbox: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        """Mark the action with outcome at now, and write inbox if given, in
        one unit; the action as updated, or None if it was dispatched
        already (T504)."""
        ...

    def add_action(self, document: dict[str, Any], *, day: str, budget: int) -> bool:
        """Add actions/{action_id} and count its spend on day; False if it is
        there already. Raises OverBudget past budget (cfi_api.store)."""
        ...


class History:
    """A customer's orders, newest placed first, each as its latest score
    entry: read from their orders and score history a page at a time, only
    as far as a rule asks, and once per decide() whatever the rules ask.

    Orders go by when they were placed, not by their latest scoring, so a
    late rating of an older order does not make it the newest.
    """

    PAGE = 20
    MOST = 50  # orders read at most; a longer streak counts from the 50th

    def __init__(self, store: Automations, customer_id: str) -> None:
        self._store, self._customer_id = store, customer_id
        self._order_ids: list[str] = []
        self._orders_after: Any = None
        self._orders_done = False
        self._latest: dict[str, Mapping[str, Any]] = {}
        self._scores_after: Any = None
        self._scores_done = False

    def order_id(self, back: int) -> str | None:
        """The order placed back orders before the newest (0: the newest), or
        None if there is no such order."""
        while len(self._order_ids) <= back and not self._orders_done:
            page = self._store.list_orders(
                self._customer_id, limit=self.PAGE, after=self._orders_after
            )
            self._order_ids += [order["order_id"] for order in page.documents]
            self._orders_after = page.next
            self._orders_done = page.next is None
        if back >= min(len(self._order_ids), self.MOST):
            return None
        return self._order_ids[back]

    def newest(self, scoring: Scoring) -> bool:
        """True if scoring is of the customer's newest order, as placed."""
        newest = self.order_id(0)
        return newest is not None and newest == str(scoring.entry["order_id"])

    def order(self, back: int) -> Mapping[str, Any] | None:
        """The latest score entry of the order placed back orders before the
        newest (0: the newest); None if there is no such order or no scoring
        of it."""
        order_id = self.order_id(back)
        if order_id is None:
            return None
        while order_id not in self._latest and not self._scores_done:
            page = self._store.list_scores(
                self._customer_id, limit=self.PAGE, after=self._scores_after
            )
            for entry in page.documents:  # newest first: the first is the latest
                self._latest.setdefault(entry["order_id"], entry)
            self._scores_after = page.next
            self._scores_done = page.next is None
        return self._latest.get(order_id)

    def streak(self, quadrant: str, start: int = 0) -> list[Mapping[str, Any]]:
        """The orders from start orders before the newest back, while they
        are in quadrant, newest first: empty if that one is not."""
        found: list[Mapping[str, Any]] = []
        while (entry := self.order(start + len(found))) is not None:
            if entry["quadrant"] != quadrant:
                break
            found.append(entry)
        return found


# --- The daily sweep (T505) ---


@dataclass(frozen=True)
class Candidate:
    """A customer a sweeping rule fires for, and what the decision is about:
    an order, or for a spell, the customer and the day it began."""

    customer_id: str
    about: str
    fire: Fire
    customer: Mapping[str, Any] | None = None  # customers/{id}, if read already


class Daily(Protocol):
    """What the sweep reads from BigQuery's features.daily (cfi_api.history)."""

    def lovemarks(self, last_day: date) -> list[Spell]:
        """Each customer in the Lovemark quadrant on last_day, with the first
        day of that spell."""
        ...


# A sweeping rule's logic: it finds its own customers, from the store,
# features.daily (None when the service has no CFI_HISTORY) and the rule's
# numbers, as of now.
Sweep = Callable[
    [Automations, Mapping[str, Any], datetime, Daily | None], list[Candidate]
]

WIN_BACK = {"quiet_days": 14, "min_churn": 0.10}


def win_back(
    store: Automations,
    condition: Mapping[str, Any],
    now: datetime,
    daily: Daily | None,
) -> list[Candidate]:
    """No order for quiet_days, and the latest order's churn risk at least
    min_churn: a voucher to come back, riskiest first, so the daily budget
    goes to them first.

    The order is the customer's latest, so the rule decides once per quiet
    spell: after a new order and another quiet_days, it can decide again.
    """
    rule = numbers(condition, WIN_BACK)
    before = now - timedelta(days=rule["quiet_days"])
    found = [
        customer
        for customer in store.quiet_customers(before)
        if customer["churn_risk"] is not None
        and customer["churn_risk"] >= rule["min_churn"]
    ]
    found.sort(key=lambda customer: (-customer["churn_risk"], customer["customer_id"]))
    return [
        Candidate(
            customer["customer_id"],
            customer["latest_order_id"],
            Fire("voucher"),
            customer,
        )
        for customer in found
    ]


LOVEMARK_ADVOCACY = {"days": 30}

# features.daily's days are Bangkok calendar days (T308).
BANGKOK = ZoneInfo("Asia/Bangkok")


def lovemark_advocacy(
    store: Automations,
    condition: Mapping[str, Any],
    now: datetime,
    daily: Daily | None,
) -> list[Candidate]:
    """A Lovemark for days days or more, up to yesterday (features.daily
    ends there): a referral invite and early access to new restaurants, by
    push.

    The decision is about the customer's Lovemark spell (the day it began),
    so it is logged once per spell; one who leaves Lovemark and comes back
    can be invited again after another days days.
    """
    rule = numbers(condition, LOVEMARK_ADVOCACY)
    days = rule["days"]
    if not isinstance(days, int) or isinstance(days, bool) or days < 1:
        raise ValueError(f"days must be a whole number, 1 or more; got {days!r}")
    if daily is None:
        logger.warning("Lovemark advocacy needs features.daily: CFI_HISTORY is unset")
        return []
    last_day = now.astimezone(BANGKOK).date() - timedelta(days=1)
    latest = last_day - timedelta(days=days - 1)
    found = sorted(
        spell for spell in daily.lovemarks(last_day) if spell.since <= latest
    )
    return [
        Candidate(
            spell.customer_id, f"{spell.customer_id}-{spell.since:%Y%m%d}", Fire("push")
        )
        for spell in found
    ]


# Each rule that sweeps, by rule_id (T505, T506).
SWEEPS: dict[str, Sweep] = {
    "win-back": win_back,
    "lovemark-advocacy": lovemark_advocacy,
}


@dataclass
class _Seen:
    """What one run has read about one customer, read once and only if a
    marketing rule fires for them."""

    consent: bool | None = None
    recent: int | None = None  # their marketing decisions within the cap
    known: set[str] = field(default_factory=set)  # those actions' ids


class _Run:
    """One decide() or sweep(): the guardrails' settings, the rules, the local
    day and quiet hours, and what it has read about each customer."""

    def __init__(self, store: Automations, now: datetime, guard: Guardrails) -> None:
        self.store, self.now, self.guard = store, now, guard
        self.rules = store.list_rules()
        self.marketing = {r["rule_id"] for r in self.rules if r["kind"] == MARKETING}
        self.day, self.quiet = guard.local_day(now), guard.quiet_until(now)
        self.seen: dict[str, _Seen] = {}

    @classmethod
    def start(cls, store: Automations, now: datetime, who: str) -> "_Run | None":
        """A run, or None when automations are paused (the global switch)."""
        guard = Guardrails.from_document(store.automation_settings())
        if not guard.enabled:
            logger.info("Automations are paused: nothing decided for %s", who)
            return None
        return cls(store, now, guard)

    def active(self, logic: Mapping[str, Any]) -> list[dict[str, Any]]:
        """The rules that are not off (their own kill switch) and have logic."""
        return [
            rule
            for rule in self.rules
            if rule["status"] != OFF and rule["rule_id"] in logic
        ]

    def consider(
        self,
        rule: Mapping[str, Any],
        customer_id: str,
        order_id: str,
        fire: Fire,
        worth: int,
        customer: Mapping[str, Any] | None = None,
        *,
        trigger_at: datetime,
    ) -> dict[str, Any] | None:
        """Put a rule's decision to fire through the guardrails, and log it if
        it passes: the action logged, or None. customer, when the caller has
        read it already, saves reading it again for its consent; trigger_at
        is when what the rule decided on happened."""
        send_at = self.now
        if rule["kind"] == MARKETING:
            seen = self.seen.setdefault(customer_id, _Seen())
            if seen.consent is None:
                document = customer or self.store.customer_document(customer_id)
                seen.consent = consents(document)
            if not seen.consent:
                _held(rule, customer_id, "no marketing consent")
                return None
            if seen.recent is None:
                since = self.now - timedelta(days=self.guard.cap_days)
                found = self.store.customer_actions(customer_id, since)
                seen.recent = sum(a["rule_id"] in self.marketing for a in found)
                seen.known = {a["action_id"] for a in found}
            if action_id(rule["rule_id"], order_id) in seen.known:
                return None  # decided on this order already: nothing to hold back
            if seen.recent >= self.guard.cap_actions:
                cap = f"{self.guard.cap_actions} in {self.guard.cap_days} days"
                _held(rule, customer_id, f"frequency cap ({cap})")
                return None
            send_at = self.quiet or self.now
        document = action_document(
            rule, customer_id, order_id, fire, worth, self.now, send_at, trigger_at
        )
        try:
            added = self.store.add_action(
                document, day=self.day, budget=self.guard.daily_budget
            )
        except OverBudget:
            _held(rule, customer_id, f"daily budget ({self.day})")
            return None
        if not added:
            return None
        if rule["kind"] == MARKETING:
            seen = self.seen[customer_id]
            seen.recent = (seen.recent or 0) + 1
            seen.known.add(document["action_id"])
        return document


def _held(rule: Mapping[str, Any], customer_id: str, why: str) -> None:
    logger.info("%s held back for %s: %s", rule["rule_id"], customer_id, why)


def decide(store: Automations, scoring: Scoring, now: datetime) -> list[dict[str, Any]]:
    """Ask every rule that is on and has logic about scoring, and log each
    that fires and passes the guardrails. The decisions logged now, in rule
    order: none for a rule that had decided on this order already.

    A rule whose condition or action the logic refuses is skipped and logged
    as an error, so one bad rule never stops the others.
    """
    run = _Run.start(store, now, scoring.customer_id)
    if run is None:
        return []
    decided = []
    history = History(store, scoring.customer_id)
    scored_at = moment(scoring.entry["at"])
    for rule in run.active(LOGIC):
        try:
            fire = LOGIC[rule["rule_id"]](scoring, rule["condition"], history)
            worth = cost(rule)
        except ValueError:
            logger.exception("Rule %s was skipped: its numbers", rule["rule_id"])
            continue
        if fire is None:
            continue
        order_id = fire.order_id or scoring.entry["order_id"]
        action = run.consider(
            rule, scoring.customer_id, order_id, fire, worth, trigger_at=scored_at
        )
        if action is not None:
            decided.append(action)
    return decided


def sweep(
    store: Automations, now: datetime, daily: Daily | None = None
) -> list[dict[str, Any]]:
    """The daily sweep (T505): ask every rule that is on and sweeps which
    customers it fires for, and log each decision that passes the
    guardrails, as decide() does. The decisions logged now, in rule order.
    daily is features.daily, for the rules that read it.
    """
    run = _Run.start(store, now, "the daily sweep")
    if run is None:
        return []
    decided = []
    for rule in run.active(SWEEPS):
        try:
            found = SWEEPS[rule["rule_id"]](store, rule["condition"], now, daily)
            worth = cost(rule)
        except ValueError:
            logger.exception("Rule %s was skipped: its numbers", rule["rule_id"])
            continue
        for candidate in found:
            action = run.consider(
                rule,
                candidate.customer_id,
                candidate.about,
                candidate.fire,
                worth,
                candidate.customer,
                trigger_at=now,
            )
            if action is not None:
                decided.append(action)
    return decided


def decide_on_issue(
    store: Automations, order: Mapping[str, Any], now: datetime
) -> list[dict[str, Any]]:
    """An order that reports an issue (T506): ask every rule that is on and
    fires on issues, and log each decision that passes the guardrails, as
    decide() does. order is orders/{order_id}, as saved.
    """
    run = _Run.start(store, now, order["customer_id"])
    if run is None:
        return []
    decided = []
    issues = [moment(issue["at"]) for issue in order["issues"]]
    reported_at = min(issues, default=now)  # the first issue: what it acts on
    for rule in run.active(ON_ISSUE):
        try:
            fire = ON_ISSUE[rule["rule_id"]](order, rule["condition"])
            worth = cost(rule)
        except ValueError:
            logger.exception("Rule %s was skipped: its numbers", rule["rule_id"])
            continue
        if fire is None:
            continue
        action = run.consider(
            rule,
            order["customer_id"],
            order["order_id"],
            fire,
            worth,
            trigger_at=reported_at,
        )
        if action is not None:
            decided.append(action)
    return decided


# --- Sending (T504) ---

# The most actions one dispatch sends; the rest go a minute later.
DISPATCH_LIMIT = 100


def refusal(rule_id: str, status: str) -> str | None:
    """Why rule_id may not take status, or None: a rule acts (test or live)
    only through a channel that can send now."""
    if status not in ACTING:
        return None
    channel = RULE_CHANNELS.get(rule_id)
    if channel is None:
        return f"{rule_id} has no logic, so it has nothing to send"
    if channel not in READY_CHANNELS:
        return f"{rule_id} sends by {channel}, which has no channel yet ({COMING[channel]})"
    return None


def inbox_document(action: Mapping[str, Any], now: datetime) -> dict[str, Any]:
    """customers/{customer_id}/inbox/{action_id} for an in-app action, checked."""
    document = {
        "action_id": action["action_id"],
        "rule_id": action["rule_id"],
        "message": MESSAGES[action["rule_id"]],
        "sent_at": now,
        "read_at": None,
    }
    check("inbox", document)
    return document


def _stop(
    store: Automations,
    action: Mapping[str, Any],
    guard: Guardrails,
    rules: Mapping[str, Mapping[str, Any]],
) -> str | None:
    """Why a due action may not go out now, or None."""
    if not guard.enabled:
        return "automations are paused"
    rule = rules.get(action["rule_id"])
    if rule is None or rule["status"] not in ACTING:
        return f"the rule is {'gone' if rule is None else rule['status']}"
    if action["channel"] not in READY_CHANNELS or action["rule_id"] not in MESSAGES:
        return f"no {action['channel']} channel yet"
    if rule["kind"] == MARKETING and not consents(
        store.customer_document(action["customer_id"])
    ):
        return "no marketing consent"
    return None


def dispatch(
    store: Automations, now: datetime, limit: int = DISPATCH_LIMIT
) -> list[dict[str, Any]]:
    """Send each treatment action that is due by now, after checking it
    again; withhold the rest. The actions dispatched now, as updated, each
    with its outcome: delivered or withheld. Dispatching again sends nothing
    twice."""
    guard = Guardrails.from_document(store.automation_settings())
    rules = {rule["rule_id"]: rule for rule in store.list_rules()}
    done = []
    for action in store.due_actions(now, limit):
        why = _stop(store, action, guard, rules)
        if why is None:
            updated = store.dispatch_action(
                action["action_id"], DELIVERED, now, inbox_document(action, now)
            )
        else:
            updated = store.dispatch_action(action["action_id"], WITHHELD, now, None)
            if updated is not None:
                logger.info(
                    "%s withheld for %s: %s",
                    action["rule_id"],
                    action["customer_id"],
                    why,
                )
        if updated is not None:
            done.append(updated)
    return done
