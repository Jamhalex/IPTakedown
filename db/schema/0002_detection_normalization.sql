-- Migration 0002: Detection Normalization & Audit Spine
-- Adds core "Legal OS" tables (tenancy + audit + detection) before Module 01 drifts

BEGIN;

-- Shared audit spine: append-only case_event log
CREATE TABLE case_event (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  matter_id   uuid REFERENCES matters(id) ON DELETE RESTRICT,
  entity_type text NOT NULL,
  entity_id   uuid NOT NULL,
  event_type  text NOT NULL,
  payload_json jsonb DEFAULT '{}'::jsonb,
  actor_id    uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX case_event_org_matter_idx ON case_event (org_id, matter_id);
CREATE INDEX case_event_actor_idx ON case_event (actor_id);

-- Detection normalization modeled after the TECHLAW spine
CREATE TABLE detection_event (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id          uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  matter_id       uuid REFERENCES matters(id) ON DELETE RESTRICT,
  source_type     text NOT NULL,
  source_locator  text NOT NULL,
  detected_at     timestamptz NOT NULL DEFAULT now(),
  state           text NOT NULL DEFAULT 'new'
                    CHECK (state IN ('new','triaged','confirmed','false_positive','ignored')),
  created_at      timestamptz NOT NULL DEFAULT now(),
  created_by_actor_id uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  notes           text
);
CREATE INDEX detection_event_org_state_idx ON detection_event (org_id, state);
CREATE INDEX detection_event_org_matter_idx ON detection_event (org_id, matter_id);

CREATE TABLE detection_artifact (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id              uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  detection_event_id  uuid NOT NULL REFERENCES detection_event(id) ON DELETE CASCADE,
  artifact_type       text NOT NULL,
  uri                 text NOT NULL,
  hash                text,
  captured_at         timestamptz NOT NULL DEFAULT now(),
  metadata            jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX detection_artifact_org_idx ON detection_artifact (org_id);

CREATE TABLE match (
  id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id                uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  detection_event_id    uuid NOT NULL REFERENCES detection_event(id) ON DELETE CASCADE,
  work_id               uuid NOT NULL REFERENCES works(id) ON DELETE RESTRICT,
  confidence            numeric(5,4) NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
  method                text NOT NULL,
  decision_state        text NOT NULL DEFAULT 'pending'
                         CHECK (decision_state IN ('pending','accepted','rejected')),
  decided_by_actor_id   uuid REFERENCES actors(id) ON DELETE RESTRICT,
  decided_at            timestamptz,
  rationale             text,
  created_at            timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX match_org_idx ON match (org_id);
CREATE INDEX match_detection_idx ON match (detection_event_id);

COMMIT;

-- rollback
BEGIN;
DROP TABLE IF EXISTS match;
DROP TABLE IF EXISTS detection_artifact;
DROP TABLE IF EXISTS detection_event;
DROP TABLE IF EXISTS case_event;
COMMIT;
