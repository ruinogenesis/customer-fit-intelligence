-- T507: what each rule's decisions were followed by, for uplift, read from
-- raw (bigquery/raw.sql). Run it after raw.sql, once per project and again
-- after a change:
--
--   bq query --project_id=cfi-dev-th26 --location=asia-southeast3 \
--     --use_legacy_sql=false < bigquery/experiments.sql
--
-- api/tests/test_experiments.py runs this file on DuckDB (through sqlglot)
-- over simulated events and decisions, so keep to SQL that sqlglot translates.

CREATE SCHEMA IF NOT EXISTS experiments
OPTIONS (
  location = 'asia-southeast3',
  description = 'Rule decisions and what followed them, for uplift (T507)'
);

-- One row per rule, customer and mode (a dry run or not): the customer's
-- first decision of the rule in that mode, as the arms are drawn per
-- customer, with what followed it as known at horizon. Its windows count
-- from trigger_at, when what the rule decided on happened, as labels.sql
-- counts them from an order:
--   reorder_14d: the customer placed an order within 14 days after it.
--   churn_30d: 30 days passed with no order.
-- A label is NULL while its window is still open at horizon. GET
-- /experiments/{rule_id} passes now (cfi_api.history).
CREATE OR REPLACE TABLE FUNCTION experiments.outcomes(horizon TIMESTAMP) AS
SELECT
  rule_id,
  customer_id,
  arm,
  dry_run,
  trigger_at,
  CASE
    WHEN next_placed_at <= TIMESTAMP_ADD(trigger_at, INTERVAL 14 DAY) THEN TRUE
    WHEN TIMESTAMP_ADD(trigger_at, INTERVAL 14 DAY) <= horizon THEN FALSE
  END AS reorder_14d,
  CASE
    WHEN next_placed_at <= TIMESTAMP_ADD(trigger_at, INTERVAL 30 DAY) THEN FALSE
    WHEN TIMESTAMP_ADD(trigger_at, INTERVAL 30 DAY) <= horizon THEN TRUE
  END AS churn_30d
FROM (
  -- Each first decision with the customer's first order placed after it,
  -- by horizon, if any.
  SELECT
    decided.rule_id,
    decided.customer_id,
    decided.arm,
    decided.dry_run,
    decided.trigger_at,
    MIN(later.placed_at) AS next_placed_at
  FROM (
    SELECT rule_id, customer_id, arm, dry_run, trigger_at
    FROM (
      SELECT
        JSON_VALUE(document, '$.rule_id') AS rule_id,
        JSON_VALUE(document, '$.customer_id') AS customer_id,
        JSON_VALUE(document, '$.arm') AS arm,
        JSON_VALUE(document, '$.dry_run') = 'true' AS dry_run,
        TIMESTAMP(JSON_VALUE(document, '$.trigger_at')) AS trigger_at,
        ROW_NUMBER() OVER (
          PARTITION BY
            JSON_VALUE(document, '$.rule_id'),
            JSON_VALUE(document, '$.customer_id'),
            JSON_VALUE(document, '$.dry_run')
          ORDER BY
            TIMESTAMP(JSON_VALUE(document, '$.decided_at')),
            JSON_VALUE(document, '$.action_id')
        ) AS nth
      FROM raw.actions
    )
    WHERE nth = 1 AND trigger_at <= horizon
  ) AS decided
  LEFT JOIN (
    SELECT
      JSON_VALUE(document, '$.customer_id') AS customer_id,
      TIMESTAMP(JSON_VALUE(document, '$.placed_at')) AS placed_at
    FROM raw.orders
  ) AS later
    ON later.customer_id = decided.customer_id
    AND later.placed_at > decided.trigger_at
    AND later.placed_at <= horizon
  GROUP BY
    decided.rule_id,
    decided.customer_id,
    decided.arm,
    decided.dry_run,
    decided.trigger_at
);
