-- Migration 0006: Case + Work + Target linking tables (expand-only)

BEGIN;

CREATE TABLE IF NOT EXISTS cases (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  matter_id   uuid REFERENCES matters(id) ON DELETE RESTRICT,
  notice_id   uuid REFERENCES notices(id) ON DELETE RESTRICT,
  title       text,
  status      text NOT NULL DEFAULT 'open' CHECK (status IN ('open','hold','closed','archived')),
  external_ref text,
  created_by  uuid REFERENCES actors(id) ON DELETE RESTRICT,
  created_at  timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, external_ref)
);

CREATE TABLE IF NOT EXISTS infringement_targets (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  target_type text NOT NULL CHECK (target_type IN ('url','domain','account','other')),
  locator     text NOT NULL,
  created_by  uuid REFERENCES actors(id) ON DELETE RESTRICT,
  created_at  timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, target_type, locator)
);

CREATE TABLE IF NOT EXISTS case_works (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  case_id     uuid NOT NULL REFERENCES cases(id) ON DELETE RESTRICT,
  work_id     uuid NOT NULL REFERENCES works(id) ON DELETE RESTRICT,
  evidence_id uuid,
  created_by  uuid REFERENCES actors(id) ON DELETE RESTRICT,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_case_works_unique
  ON case_works (case_id, work_id, evidence_id);
CREATE INDEX IF NOT EXISTS idx_case_works_org_case
  ON case_works (org_id, case_id);

CREATE TABLE IF NOT EXISTS case_targets (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  case_id     uuid NOT NULL REFERENCES cases(id) ON DELETE RESTRICT,
  target_id   uuid NOT NULL REFERENCES infringement_targets(id) ON DELETE RESTRICT,
  created_by  uuid REFERENCES actors(id) ON DELETE RESTRICT,
  created_at  timestamptz NOT NULL DEFAULT now(),
  UNIQUE (case_id, target_id)
);
CREATE INDEX IF NOT EXISTS idx_case_targets_org_case
  ON case_targets (org_id, case_id);

COMMIT;
