-- Migration 0009: Deadlines table for statutory reinstatement tracking

BEGIN;

CREATE TABLE IF NOT EXISTS deadlines (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  counter_notice_id uuid REFERENCES counter_notices(id) ON DELETE RESTRICT,
  notice_id      uuid REFERENCES notices(id) ON DELETE RESTRICT,
  deadline_type  text NOT NULL CHECK (deadline_type IN ('REINSTATEMENT_10_14_BD')),
  due_at         timestamptz NOT NULL,
  status         text NOT NULL DEFAULT 'open'
                  CHECK (status IN ('open','warned','missed','met')),
  warned_at      timestamptz,
  missed_at      timestamptz,
  created_by     uuid REFERENCES actors(id) ON DELETE RESTRICT,
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_by     uuid REFERENCES actors(id) ON DELETE RESTRICT,
  updated_at     timestamptz NOT NULL DEFAULT now(),
  metadata       jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_deadlines_org_status ON deadlines(org_id, status);
CREATE INDEX IF NOT EXISTS idx_deadlines_due ON deadlines(due_at);
CREATE INDEX IF NOT EXISTS idx_deadlines_counter ON deadlines(counter_notice_id);

COMMIT;

-- rollback
BEGIN;
DROP INDEX IF EXISTS idx_deadlines_counter;
DROP INDEX IF EXISTS idx_deadlines_due;
DROP INDEX IF EXISTS idx_deadlines_org_status;
DROP TABLE IF EXISTS deadlines;
COMMIT;
