-- Migration 0004: API keys + human actor type
-- Adds api_keys table for REST authentication and allows "human" actor_type.

BEGIN;

ALTER TABLE actors
  DROP CONSTRAINT IF EXISTS actors_actor_type_check;
ALTER TABLE actors
  ADD CONSTRAINT actors_actor_type_check
  CHECK (actor_type IN ('lawyer','engineer','staff','system','human'));

CREATE TABLE IF NOT EXISTS api_keys (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id     uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  actor_id   uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  name       text NOT NULL,
  key_hash   text NOT NULL,
  scope      text NOT NULL DEFAULT 'read',
  is_active  boolean NOT NULL DEFAULT true,
  revoked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS api_keys_key_hash_idx ON api_keys (key_hash);
CREATE INDEX IF NOT EXISTS api_keys_org_idx ON api_keys (org_id);

COMMIT;

-- rollback
BEGIN;

DROP INDEX IF EXISTS api_keys_org_idx;
DROP INDEX IF EXISTS api_keys_key_hash_idx;
DROP TABLE IF EXISTS api_keys;

ALTER TABLE actors
  DROP CONSTRAINT IF EXISTS actors_actor_type_check;
ALTER TABLE actors
  ADD CONSTRAINT actors_actor_type_check
  CHECK (actor_type IN ('lawyer','engineer','staff','system'));

COMMIT;
