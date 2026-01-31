-- Migration 0005: Ensure audit_events append-only table exists

BEGIN;

CREATE TABLE IF NOT EXISTS audit_events (
  id            bigserial PRIMARY KEY,
  org_id         uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  actor_id       uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  occurred_at    timestamptz NOT NULL DEFAULT now(),
  entity_type    text NOT NULL,
  entity_id      uuid NOT NULL,
  action         text NOT NULL,
  before_state   jsonb,
  after_state    jsonb,
  justification  text,
  request_id     text,
  ip_address     inet
);

CREATE OR REPLACE FUNCTION deny_mutation_audit_events()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'audit_events is append-only';
END;
$$;

DROP TRIGGER IF EXISTS trg_no_update_audit_events ON audit_events;
CREATE TRIGGER trg_no_update_audit_events
BEFORE UPDATE OR DELETE ON audit_events
FOR EACH ROW
EXECUTE FUNCTION deny_mutation_audit_events();

COMMIT;

-- rollback
BEGIN;
DROP TRIGGER IF EXISTS trg_no_update_audit_events ON audit_events;
DROP FUNCTION IF EXISTS deny_mutation_audit_events();
DROP TABLE IF EXISTS audit_events;
COMMIT;
