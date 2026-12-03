# Firestore documents

Made from `fitcore.documents` (T301) by
`python -m fitcore.documents > fitcore/DOCUMENTS.md`; do not edit by hand.
The API checks every document against these schemas before it writes it.
Timestamps carry a timezone and are kept in UTC; money is whole satang.

## `events/{event_id}`

One per event received, written by the API: an event as received, and what it got back.

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `event` | map |  | The event as received and validated (fitcore.schemas) |
| `result` | map |  | What POST /events answered |
| `result.event_id` | UUID, as text |  | The event's id, as text |
| `result.customer_id` | id |  | The event's customer |
| `result.duplicate` | boolean |  | True if this event_id was already received |
| `result.order_id` | id | or null | The order this event re-scored; null if none |
| `result.scores` | map | or null | That order's new scores; null if none changed |
| `result.scores.respect` | number | 0 to 1 | Respect |
| `result.scores.love` | number | 0 to 1 | Love |
| `result.scores.convenience` | number | 0 to 1 | Convenience value |
| `result.scores.trust` | number | 0 to 1 | Trust |
| `result.scores.fit` | number | 0 to 1 | Overall fit |
| `result.scores.churn_risk` | number | 0 to 1 | Chance of no order in the next 30 days |
| `result.scores.quadrant` | string | one of `lovemark`, `brand`, `fad`, `product` | Love-matrix quadrant, from the model's lines (D5) |
| `result.drivers` | list of strings | or null | The inputs that moved that order's fit most, biggest first (at most 3); null if no score changed |
| `result.model_version` | string |  | The model that scored it |
| `expires_at` | timestamp |  | When Firestore's TTL policy deletes it: 30 days after the API received it (T305); BigQuery keeps every event |

## `customers/{customer_id}`

One per customer, written by the API: a customer's expectations and latest scores.

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `customer_id` | id |  | The customer |
| `expectations` | map | keys x2..x8 | Expectation per input, x2..x8 (x1 is judged against the promise) |
| `expectations.{key}.mean` | number |  | Exponentially weighted mean, in the input's units |
| `expectations.{key}.weight` | number | 0 or more | Effective number of observations behind it |
| `expectations.{key}.last_seen` | timestamp | or null | When the last observation came in; null before the first |
| `latest_order_id` | id | or null | The latest order placed; null before the first |
| `latest_placed_at` | timestamp | or null | When it was placed; null before the first order |
| `scores` | map | or null | The latest order's latents; null before the first scoring |
| `scores.respect` | number | 0 to 1 | Respect |
| `scores.love` | number | 0 to 1 | Love |
| `scores.convenience` | number | 0 to 1 | Convenience value |
| `scores.trust` | number | 0 to 1 | Trust |
| `scores.fit` | number | 0 to 1 | Overall fit |
| `churn_risk` | number | 0 to 1; or null | The latest order's churn risk; null before the first |
| `quadrant` | string | one of `lovemark`, `brand`, `fad`, `product`; or null | The latest order's quadrant; null before the first |
| `model_version` | string |  | The model behind the scores |
| `consent` | map | or null | Their latest marketing consent (T610); null when never asked, which counts as no consent |
| `consent.marketing` | boolean |  | True if given, false if withdrawn |
| `consent.at` | timestamp |  | When the customer gave or withdrew it |
| `consent.source` | string | one of `sign_up`, `settings`, `support` | Where they did |

## `customers/{customer_id}/scores/{event_id}`

One per scoring of an order, written by the API: one scoring of one order.

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `event_id` | UUID, as text |  | The event that scored it, as text |
| `order_id` | id |  | The order scored |
| `at` | timestamp |  | When that event occurred |
| `scores` | map |  | The order's latents |
| `scores.respect` | number | 0 to 1 | Respect |
| `scores.love` | number | 0 to 1 | Love |
| `scores.convenience` | number | 0 to 1 | Convenience value |
| `scores.trust` | number | 0 to 1 | Trust |
| `scores.fit` | number | 0 to 1 | Overall fit |
| `churn_risk` | number | 0 to 1 | The order's churn risk |
| `quadrant` | string | one of `lovemark`, `brand`, `fad`, `product` | The order's quadrant |
| `contributions` | map | keys respect, love, convenience, trust, fit, churn_risk | Each input's share of how far each score sits from an order exactly as expected (every gap 0); a score's eight add up to that distance (T115) |
| `contributions.{key}.x1` | number | -1 to 1 | Speed vs promise |
| `contributions.{key}.x2` | number | -1 to 1 | App ease |
| `contributions.{key}.x3` | number | -1 to 1 | Fee load |
| `contributions.{key}.x4` | number | -1 to 1 | Order fidelity |
| `contributions.{key}.x5` | number | -1 to 1 | Courier conduct |
| `contributions.{key}.x6` | number | -1 to 1 | Food and selection |
| `contributions.{key}.x7` | number | -1 to 1 | Personalization and delight |
| `contributions.{key}.x8` | number | -1 to 1 | Recovery handling |
| `drivers` | list of strings |  | The inputs that moved fit most, up or down, biggest first (at most 3) |
| `model_version` | string |  | The model that scored it |

## `orders/{order_id}`

One per order, written by the API: an order's record and its gaps so far.

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `order_id` | id |  | The order |
| `customer_id` | id |  | Who placed it |
| `restaurant_id` | id |  | Where from |
| `placed_at` | timestamp |  | When it was placed |
| `promised_eta` | timestamp |  | When it was promised |
| `basket_value` | integer | 0 or more | Basket value, in satang |
| `fees` | integer | 0 or more | Fees, in satang |
| `promo_used` | boolean |  | True if it used a promo |
| `courier_id` | id | or null | Who delivered it; null until delivered |
| `delivered_at` | timestamp | or null | When it was delivered; null until then |
| `issues` | list of maps |  | Every order_issue, in the order received |
| `issues[].issue_type` | string | one of `missing`, `wrong`, `cold`, `late` | What went wrong |
| `issues[].at` | timestamp |  | When it was reported |
| `ratings` | map | keys food, courier, accuracy, overall | The latest rating of each kind, 1 to 5 |
| `gaps` | map | keys x1..x8 | The inputs this order has measured, in model units |

## `rules/{rule_id}`

One per automation rule, written by the API, for admins: an automation rule (T501 sets condition and action).

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `rule_id` | id |  | The rule |
| `name` | string |  | What staff call it |
| `kind` | string | one of `service`, `marketing` | service rules skip the marketing consent and frequency cap |
| `status` | string | one of `dry_run`, `test`, `live`, `off` | dry_run logs only; test and live act; off is the kill switch |
| `holdout_share` | number | 0 to 1 | Share of customers held out: 0.5 in test, 0.1 when live |
| `condition` | map |  | The numbers its logic fires on, over the logic's own defaults (cfi_api.engine, T501) |
| `action` | map |  | What it sends: value, a voucher's or credit's worth in satang, over the logic's own default (T502) |
| `caps` | map |  | Not used: the guardrails are the same for every rule (settings/automations, T502) |
| `updated_at` | timestamp |  | When it last changed |

## `actions/{action_id}`

One per rule decision, written by the rules service: one decision of one rule, holdouts included.

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `action_id` | id |  | The action |
| `rule_id` | id |  | The rule that decided it |
| `customer_id` | id |  | For whom |
| `arm` | string | one of `treatment`, `holdout` | treatment acts; holdout is only logged |
| `channel` | string | one of `push`, `in_app`, `email`, `voucher` | Where it goes |
| `dry_run` | boolean |  | True if the rule was in dry_run, so nothing was sent |
| `decided_at` | timestamp |  | When the rule decided |
| `trigger_at` | timestamp |  | When what it decided on happened: the scored or reported event, or the sweep; uplift's 14 and 30 days count from here (T507) |
| `cost` | integer | 0 or more | What it spends from the daily budget if sent: a voucher's or credit's worth; 0 for a message (T502) |
| `send_at` | timestamp |  | When it may go out: at once, or when quiet hours end for a marketing action (T502) |
| `outcome` | string | one of `delivered`, `opened`, `clicked`, `redeemed`, `failed`, `withheld`; or null | The furthest it got: withheld when a check at send time stopped it (T504); null until known |
| `dispatched_at` | timestamp | or null | When it was sent or withheld; null until then, and always for a dry run or a holdout (T504) |

## `customers/{customer_id}/inbox/{action_id}`

One per in-app message sent, written by the rules service: an in-app message (T504).

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `action_id` | id |  | The action that sent it |
| `rule_id` | id |  | The rule that decided it |
| `message` | string |  | Which message: the app holds its words (cfi_api.engine) |
| `sent_at` | timestamp |  | When it was sent |
| `read_at` | timestamp | or null | When the customer opened it; null until then |

## `settings/automations`

One per group of settings (one: automations), written by admins: the guardrails every rule shares (T502).

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `enabled` | boolean |  | False is the global kill switch: no rule decides anything |
| `frequency_cap` | map |  | Service rules are exempt |
| `frequency_cap.actions` | integer | 1 or more | At most this many marketing decisions per customer |
| `frequency_cap.days` | integer | 1 or more | over the last this many days, both arms counted |
| `quiet_hours` | map |  | A marketing action decided then waits until they end |
| `quiet_hours.start` | string |  | When they start, HH:MM local time |
| `quiet_hours.end` | string |  | When they end, HH:MM; before start means the next morning |
| `quiet_hours.time_zone` | string | one of `Asia/Bangkok` | The customers' time zone (one market, D7) |
| `daily_budget` | integer | 0 or more | Vouchers and credits the treatment arm may spend per local day; once it is spent, no rule that spends decides again that day |
| `updated_at` | timestamp |  | When it last changed |

## `budget/{day}`

One per local day of spending, written by the rules service: what the rules spent on one local day (T502).

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `day` | string |  | The local day, YYYY-MM-DD |
| `spent` | integer | 0 or more | The treatment arm's vouchers and credits that day, so far |
| `updated_at` | timestamp |  | When it last changed |

## `models/{version}`

One per model version, written by the training pipeline: a model version in the registry (T310).

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `version` | id |  | The model version |
| `status` | string | one of `candidate`, `live`, `retired` | Only one version is live at a time |
| `path` | string |  | Its model.json in Cloud Storage; model_card.md sits next to it |
| `sha256` | string |  | model.json's SHA-256, checked before it is used |
| `metrics` | map |  | Held-out metrics by name, such as churn_auc |
| `created_at` | timestamp |  | When it was trained |
| `promoted_at` | timestamp | or null | When it last went live; null if never |

## `users/{uid}`

One per dashboard user, written by admins: a dashboard user (T303).

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `uid` | id |  | Their Firebase Auth uid |
| `email` | email |  | Their sign-in email |
| `role` | string | one of `admin`, `analyst`, `viewer` | Their role; T303 keeps it in step with the custom claim |
| `updated_at` | timestamp |  | When their role last changed |

## `restaurants/{restaurant_id}`

One per restaurant, with its menu, written by admins (python -m cfi_api.restaurants, T602): a restaurant and its menu (T602).

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `restaurant_id` | id |  | The restaurant: the id its orders carry |
| `name` | string |  | Its name, as customers see it |
| `cuisine` | string |  | What it cooks, as customers browse it |
| `delivery_fee` | integer | 0 or more | What delivery from it costs |
| `delivery_minutes` | integer | 1 to 240 | How long its orders usually take to arrive |
| `open` | boolean |  | Whether it takes orders: the catalog leaves out one that is not |
| `dishes` | list of maps |  | Its menu, in the order it lists them |
| `dishes[].dish_id` | id |  | The dish, unique across the catalog |
| `dishes[].name` | string |  | What the menu calls it |
| `dishes[].description` | string |  | A line about it, for the menu |
| `dishes[].price` | integer | 0 or more | What it costs |
| `updated_at` | timestamp |  | When it last changed |

## `receipts/{order_id}`

One per order paid for in the ordering app, written by the API (POST /orders, T603): what a customer bought and paid for (T603).

Prices are as they were when the order was placed, so a later change to
the menu leaves the receipt as it was.

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `order_id` | id |  | The order: its orders/{order_id} once order_placed is scored |
| `customer_id` | id |  | Who bought it |
| `restaurant_id` | id |  | Where from |
| `restaurant_name` | string |  | The restaurant's name then |
| `lines` | list of maps |  | What was in the cart, in the order it was |
| `lines[].dish_id` | id |  | The dish |
| `lines[].name` | string |  | What the menu called it then |
| `lines[].price` | integer | 0 or more | What one cost then |
| `lines[].quantity` | integer | 1 or more | How many |
| `food` | integer | 0 or more | What the dishes came to: each line's price times quantity |
| `delivery_fee` | integer | 0 or more | The restaurant's delivery fee then |
| `small_order_fee` | integer | 0 or more | The small-order fee: 0 unless the food came to little |
| `total` | integer | 0 or more | What was charged: the food and both fees |
| `gateway` | string | one of `sandbox` | Who took the payment |
| `charge_id` | id |  | The payment, as the gateway knows it |
| `placed_at` | timestamp |  | When it was paid for |
| `promised_eta` | timestamp |  | When it was promised to arrive |

## `profiles/{customer_id}`

One per customer of the ordering app who saved a delivery address, written by the API, for that customer (PUT /profiles/{customer_id}/address, T614): where a customer of the ordering app wants
orders delivered (T614).

Kept for delivery alone, on the contract basis of the PDPA: it is not
exported, scored or shown to staff screens, and apps cannot read it.

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `customer_id` | id |  | Whose: their Firebase user id |
| `address` | string |  | Where to deliver, as the customer wrote it |
| `courier_note` | string |  | For the courier, such as where to leave it; may be empty |
| `updated_at` | timestamp |  | When the customer last changed it |

## `deliveries/{order_id}`

One per order paid for in the ordering app, for 30 days, written by the API, with the receipt (POST /orders, T603): where an order went, copied from the profile
when it was paid for (T603), and its sandbox courier's run (T604).

Its own document, so Firestore's TTL policy deletes it 30 days on and
the receipt stays; a later change to the profile leaves it as it was.
Until the courier arrives, due_at says when it will; then due_at is null
and delivered_at says when it did.

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `order_id` | id |  | The order: its receipts/{order_id} |
| `customer_id` | id |  | Whose order |
| `address` | string |  | Where it went, as the profile said then |
| `courier_note` | string |  | The note for the courier then; may be empty |
| `expires_at` | timestamp |  | When Firestore's TTL policy deletes it: 30 days after the order was paid for |
| `courier_id` | id |  | The sandbox courier taking it |
| `due_at` | timestamp | or null | When the courier will arrive; null once delivered. The courier job delivers what is due |
| `delivered_at` | timestamp | or null | When it was delivered; null until then |

## `issue_reports/{order_id}`

One per order a customer reported a problem with, and its refund, written by the API, for that customer (POST .../deliveries/{order_id}/issue, T606): a customer's report of a problem with a
delivered order, and its refund (T606). One per order, never written over.

Missing or wrong items refund the dishes named, in full; cold food a
share of the food; lateness the delivery fee. The refund is 0, with no
refund_id, when nothing was due.

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `order_id` | id |  | The order: its receipts/{order_id} |
| `customer_id` | id |  | Whose order |
| `issue_type` | string | one of `missing`, `wrong`, `cold`, `late` | What went wrong |
| `dishes` | list of maps |  | The dishes missing or wrong, at the receipt's prices; empty for cold or late |
| `dishes[].dish_id` | id |  | The dish |
| `dishes[].name` | string |  | What the menu called it then |
| `dishes[].price` | integer | 0 or more | What one cost then |
| `dishes[].quantity` | integer | 1 or more | How many |
| `refund` | integer | 0 or more | What was refunded to the card |
| `gateway` | string | one of `sandbox` | Who refunded it |
| `refund_id` | id | or null | The refund, as the gateway knows it; null when nothing was refunded |
| `reported_at` | timestamp |  | When the customer reported it |

## `outbox/{event_id}`

One per event or rule decision whose changes Pub/Sub does not have yet, written by the API and the rules service: changes on their way to BigQuery (T306, T507).

| Field | Type | Values | Meaning |
| --- | --- | --- | --- |
| `event_id` | UUID, as text |  | The event that wrote them, as text; for a decision, a UUID made from its path |
| `messages` | list of strings |  | One Pub/Sub message per document the event wrote: a row of raw.changes, as JSON text |
| `created_at` | timestamp |  | When they were written: each message's written_at |
