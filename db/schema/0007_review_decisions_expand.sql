-- Migration 0007: Review decisions (expand-only)

BEGIN;

CREATE TABLE IF NOT EXISTS review_decisions (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  case_id     uuid NOT NULL REFERENCES cases(id) ON DELETE RESTRICT,
  review_type text NOT NULL CHECK (review_type IN ('STANDING','FAIR_USE','GOOD_FAITH','COUNTER_REVIEW')),
  decision    text NOT NULL CHECK (decision IN ('APPROVE','REJECT','NEEDS_INFO')),
  rationale   text,
  reviewer_id uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_review_decisions_case
  ON review_decisions (case_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_review_decisions_org
  ON review_decisions (org_id, created_at DESC);

COMMIT;
