-- Migration 0008: Legal actions + attorney approvals (expand-only)

BEGIN;

CREATE TABLE IF NOT EXISTS legal_actions (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  case_id     uuid REFERENCES cases(id) ON DELETE RESTRICT,
  action_type text NOT NULL CHECK (action_type IN ('NOTICE_DRAFT','NOTICE_SENT')),
  subject_ref text,
  payload_hash text,
  created_by  uuid REFERENCES actors(id) ON DELETE RESTRICT,
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_legal_actions_case
  ON legal_actions (case_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_legal_actions_subject
  ON legal_actions (subject_ref, action_type, created_at DESC);

CREATE TABLE IF NOT EXISTS attorney_approvals (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  legal_action_id uuid NOT NULL REFERENCES legal_actions(id) ON DELETE RESTRICT,
  attorney_id   uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  approved_at   timestamptz NOT NULL DEFAULT now(),
  approval_hash text NOT NULL,
  note          text
);

CREATE INDEX IF NOT EXISTS idx_attorney_approvals_action
  ON attorney_approvals (legal_action_id, approved_at DESC);

CREATE OR REPLACE FUNCTION enforce_approval_hash_matches_action()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  action_hash text;
BEGIN
  SELECT payload_hash INTO action_hash FROM legal_actions WHERE id = NEW.legal_action_id;
  IF action_hash IS NULL OR action_hash = '' THEN
    RAISE EXCEPTION 'legal_action payload_hash is required for approval';
  END IF;
  IF NEW.approval_hash IS NULL OR NEW.approval_hash = '' THEN
    RAISE EXCEPTION 'approval_hash is required';
  END IF;
  IF NEW.approval_hash <> action_hash THEN
    RAISE EXCEPTION 'approval_hash must match legal_action payload_hash';
  END IF;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_enforce_approval_hash_matches_action ON attorney_approvals;
CREATE TRIGGER trg_enforce_approval_hash_matches_action
BEFORE INSERT ON attorney_approvals
FOR EACH ROW
EXECUTE FUNCTION enforce_approval_hash_matches_action();

CREATE OR REPLACE FUNCTION enforce_notice_sent_requires_approval()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  approval_exists boolean;
BEGIN
  IF NEW.action_type = 'NOTICE_SENT' THEN
    SELECT EXISTS (
      SELECT 1
      FROM legal_actions draft
      JOIN attorney_approvals appr ON appr.legal_action_id = draft.id
      WHERE draft.action_type = 'NOTICE_DRAFT'
        AND draft.subject_ref = NEW.subject_ref
        AND appr.approval_hash = NEW.payload_hash
    ) INTO approval_exists;
    IF NOT approval_exists THEN
      RAISE EXCEPTION 'NOTICE_SENT requires attorney approval';
    END IF;
  END IF;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_enforce_notice_sent_requires_approval ON legal_actions;
CREATE TRIGGER trg_enforce_notice_sent_requires_approval
BEFORE INSERT ON legal_actions
FOR EACH ROW
EXECUTE FUNCTION enforce_notice_sent_requires_approval();

COMMIT;
