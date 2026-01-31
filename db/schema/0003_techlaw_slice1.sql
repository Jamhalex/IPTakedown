-- Migration 0003: TechLaw Module 01 Normalization Slice
-- Upgrades detection/match normalization to the TechLaw slice 1 schema.

BEGIN;

DO $$
BEGIN
    CREATE TYPE detection_state AS ENUM ('new','triaged','confirmed','false_positive','ignored');
EXCEPTION
    WHEN duplicate_object THEN NULL;
END $$;

DO $$
BEGIN
    CREATE TYPE match_decision AS ENUM ('pending','accepted','rejected');
EXCEPTION
    WHEN duplicate_object THEN NULL;
END $$;

CREATE TABLE IF NOT EXISTS role_assignments (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id     uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  actor_id   uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  role       text NOT NULL,
  scope_type text,
  scope_id   uuid,
  created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE case_event
  ALTER COLUMN payload_json SET DEFAULT '{}'::jsonb;
UPDATE case_event SET payload_json = '{}'::jsonb WHERE payload_json IS NULL;
ALTER TABLE case_event
  ALTER COLUMN payload_json SET NOT NULL;

CREATE INDEX IF NOT EXISTS idx_case_event_org_entity
  ON case_event (org_id, entity_type, entity_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_case_event_matter
  ON case_event (org_id, matter_id, created_at DESC);

CREATE OR REPLACE FUNCTION prevent_case_event_mutation()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'case_event is append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS case_event_no_update ON case_event;
CREATE TRIGGER case_event_no_update
  BEFORE UPDATE OR DELETE ON case_event
  FOR EACH ROW EXECUTE FUNCTION prevent_case_event_mutation();

ALTER TABLE detection_event
  DROP CONSTRAINT IF EXISTS detection_event_state_check;
ALTER TABLE detection_event
  ALTER COLUMN state DROP DEFAULT;
ALTER TABLE detection_event
  ALTER COLUMN state TYPE detection_state USING state::detection_state;
ALTER TABLE detection_event
  ALTER COLUMN state SET DEFAULT 'new'::detection_state;

ALTER TABLE detection_artifact
  ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE detection_artifact
  ADD COLUMN IF NOT EXISTS created_by_actor_id uuid;
UPDATE detection_artifact AS artifact
SET created_by_actor_id = event.created_by_actor_id
FROM detection_event AS event
WHERE artifact.created_by_actor_id IS NULL
  AND artifact.detection_event_id = event.id;
ALTER TABLE detection_artifact
  ALTER COLUMN created_by_actor_id SET NOT NULL;

ALTER TABLE detection_artifact
  DROP CONSTRAINT IF EXISTS detection_artifact_detection_event_id_fkey;
ALTER TABLE detection_artifact
  ADD CONSTRAINT detection_artifact_detection_event_id_fkey
  FOREIGN KEY (detection_event_id) REFERENCES detection_event(id) ON DELETE RESTRICT;

CREATE INDEX IF NOT EXISTS idx_detection_artifact_org
  ON detection_artifact (org_id, detection_event_id);

ALTER TABLE match
  ADD COLUMN IF NOT EXISTS pair_id text;
ALTER TABLE match
  ADD COLUMN IF NOT EXISTS created_by_actor_id uuid;
UPDATE match AS matched
SET created_by_actor_id = event.created_by_actor_id
FROM detection_event AS event
WHERE matched.created_by_actor_id IS NULL
  AND matched.detection_event_id = event.id;
ALTER TABLE match
  ALTER COLUMN created_by_actor_id SET NOT NULL;

ALTER TABLE match
  DROP CONSTRAINT IF EXISTS match_decision_state_check;
ALTER TABLE match
  ALTER COLUMN decision_state DROP DEFAULT;
ALTER TABLE match
  ALTER COLUMN decision_state TYPE match_decision USING decision_state::match_decision;
ALTER TABLE match
  ALTER COLUMN decision_state SET DEFAULT 'pending'::match_decision;

CREATE UNIQUE INDEX IF NOT EXISTS idx_match_org_pair ON match (org_id, pair_id);
CREATE INDEX IF NOT EXISTS idx_match_org_detection ON match (org_id, detection_event_id);
CREATE INDEX IF NOT EXISTS idx_match_org_decision ON match (org_id, decision_state);

ALTER TABLE match
  DROP CONSTRAINT IF EXISTS match_detection_event_id_fkey;
ALTER TABLE match
  ADD CONSTRAINT match_detection_event_id_fkey
  FOREIGN KEY (detection_event_id) REFERENCES detection_event(id) ON DELETE RESTRICT;

COMMIT;

-- rollback
BEGIN;

DROP TRIGGER IF EXISTS case_event_no_update ON case_event;
DROP FUNCTION IF EXISTS prevent_case_event_mutation();

DROP INDEX IF EXISTS idx_match_org_decision;
DROP INDEX IF EXISTS idx_match_org_detection;
DROP INDEX IF EXISTS idx_match_org_pair;
DROP INDEX IF EXISTS idx_detection_artifact_org;
DROP INDEX IF EXISTS idx_case_event_matter;
DROP INDEX IF EXISTS idx_case_event_org_entity;

ALTER TABLE match
  DROP CONSTRAINT IF EXISTS match_detection_event_id_fkey;
ALTER TABLE match
  ADD CONSTRAINT match_detection_event_id_fkey
  FOREIGN KEY (detection_event_id) REFERENCES detection_event(id) ON DELETE CASCADE;

ALTER TABLE match
  DROP CONSTRAINT IF EXISTS match_decision_state_check;
ALTER TABLE match
  ALTER COLUMN decision_state TYPE text USING decision_state::text;
ALTER TABLE match
  ALTER COLUMN decision_state SET DEFAULT 'pending';
ALTER TABLE match
  ADD CONSTRAINT match_decision_state_check
  CHECK (decision_state IN ('pending','accepted','rejected'));

ALTER TABLE match
  DROP COLUMN IF EXISTS created_by_actor_id;
ALTER TABLE match
  DROP COLUMN IF EXISTS pair_id;

ALTER TABLE detection_artifact
  DROP CONSTRAINT IF EXISTS detection_artifact_detection_event_id_fkey;
ALTER TABLE detection_artifact
  ADD CONSTRAINT detection_artifact_detection_event_id_fkey
  FOREIGN KEY (detection_event_id) REFERENCES detection_event(id) ON DELETE CASCADE;

ALTER TABLE detection_artifact
  DROP COLUMN IF EXISTS created_by_actor_id;
ALTER TABLE detection_artifact
  DROP COLUMN IF EXISTS created_at;

ALTER TABLE detection_event
  DROP CONSTRAINT IF EXISTS detection_event_state_check;
ALTER TABLE detection_event
  ALTER COLUMN state TYPE text USING state::text;
ALTER TABLE detection_event
  ALTER COLUMN state SET DEFAULT 'new';
ALTER TABLE detection_event
  ADD CONSTRAINT detection_event_state_check
  CHECK (state IN ('new','triaged','confirmed','false_positive','ignored'));

DROP TABLE IF EXISTS role_assignments;
DROP TYPE IF EXISTS match_decision;
DROP TYPE IF EXISTS detection_state;

COMMIT;
