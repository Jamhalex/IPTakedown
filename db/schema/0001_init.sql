-- IPTakedown V1.1 - PostgreSQL Schema
-- Aligned to repo docs at /docs/architecture/state_machines.md and /docs/legal/provider_directory_policy.md
-- Key goals: org isolation, audit logging, evidence lifecycle (collected->locked->verified),
--            notice lifecycle (draft->in_review->approved->send_intent_created->sent),
--            "press-send" boundary with human execution + confirm-send.

BEGIN;

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS citext;

-- =========================
-- Tenancy + Actors
-- =========================
CREATE TABLE orgs (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name        text NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE actors (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  email       citext,
  display_name text NOT NULL,
  actor_type  text NOT NULL CHECK (actor_type IN ('lawyer','engineer','staff','system')),
  is_active   boolean NOT NULL DEFAULT true,
  created_at  timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, email)
);

-- =========================
-- Rights Registry (minimal spine)
-- =========================
CREATE TABLE clients (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  name        text NOT NULL,
  status      text NOT NULL DEFAULT 'active' CHECK (status IN ('active','inactive','archived')),
  created_at  timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, name)
);

CREATE TABLE matters (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  client_id   uuid NOT NULL REFERENCES clients(id) ON DELETE RESTRICT,
  title       text NOT NULL,
  status      text NOT NULL DEFAULT 'open' CHECK (status IN ('open','hold','closed','archived')),
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE works (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id        uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  matter_id     uuid NOT NULL REFERENCES matters(id) ON DELETE RESTRICT,
  title         text NOT NULL,
  work_type     text NOT NULL CHECK (work_type IN ('image','video','audio','text','software','other')),
  reference_url text,
  usco_reg_no   text,
  created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE authority_grants (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  client_id   uuid NOT NULL REFERENCES clients(id) ON DELETE RESTRICT,
  matter_id   uuid REFERENCES matters(id) ON DELETE RESTRICT,
  work_id     uuid REFERENCES works(id) ON DELETE RESTRICT,
  granted_to  text NOT NULL,
  scope_notes text,
  valid_from  date,
  valid_to    date,
  created_at  timestamptz NOT NULL DEFAULT now(),
  CHECK (matter_id IS NOT NULL OR work_id IS NOT NULL)
);

-- =========================
-- Provider Directory (curated + versioned)
-- =========================
CREATE TABLE providers (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  name        text NOT NULL,
  provider_type text NOT NULL CHECK (provider_type IN ('platform','search','host','isp','other')),
  status      text NOT NULL DEFAULT 'active' CHECK (status IN ('active','inactive','archived')),
  created_at  timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, name)
);

-- Versioned provider entries; edits require review + audit (policy in repo docs).
CREATE TABLE provider_versions (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id        uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  provider_id   uuid NOT NULL REFERENCES providers(id) ON DELETE RESTRICT,
  version_no    integer NOT NULL CHECK (version_no >= 1),
  dmca_channel  text NOT NULL CHECK (dmca_channel IN ('email','webform','api','postal','other')),
  endpoint      text NOT NULL,  -- email address or form URL or API base
  designated_agent_name text,
  designated_agent_contact text,
  notes         text,
  created_by    uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  created_at    timestamptz NOT NULL DEFAULT now(),
  approved_by   uuid REFERENCES actors(id) ON DELETE RESTRICT,
  approved_at   timestamptz,
  status        text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','in_review','approved','rejected')),
  UNIQUE (provider_id, version_no)
);

-- =========================
-- Discovery / Hunter
-- =========================
CREATE TABLE hunter_jobs (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  name        text NOT NULL,
  seeds       jsonb NOT NULL DEFAULT '[]'::jsonb,      -- seed URLs
  query_terms jsonb NOT NULL DEFAULT '[]'::jsonb,      -- search terms
  schedule    text,                                   -- optional cron-like string
  status      text NOT NULL DEFAULT 'active' CHECK (status IN ('active','paused','archived')),
  created_by  uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE detections (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id        uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  hunter_job_id uuid REFERENCES hunter_jobs(id) ON DELETE RESTRICT,
  provider_id   uuid REFERENCES providers(id) ON DELETE RESTRICT,
  detected_url  text NOT NULL,
  detected_title text,
  detected_at   timestamptz NOT NULL DEFAULT now(),
  state         text NOT NULL DEFAULT 'new'
                  CHECK (state IN ('new','triaged','confirmed','false_positive','ignored')),
  triaged_by    uuid REFERENCES actors(id) ON DELETE RESTRICT,
  triaged_at    timestamptz,
  notes         text
);

CREATE TABLE matches (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id        uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  detection_id  uuid NOT NULL REFERENCES detections(id) ON DELETE RESTRICT,
  work_id       uuid NOT NULL REFERENCES works(id) ON DELETE RESTRICT,
  method        text NOT NULL CHECK (method IN ('hash','perceptual_hash','fingerprint','manual','other')),
  confidence    numeric(5,4) NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
  explainability jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (detection_id, work_id, method)
);

-- Whitelists override automation
CREATE TABLE whitelists (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  scope_type  text NOT NULL CHECK (scope_type IN ('url','domain','account','work','provider')),
  scope_value text NOT NULL,
  reason      text NOT NULL,
  created_by  uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- =========================
-- Evidence (collected -> locked -> verified)
-- =========================
CREATE TABLE evidence_objects (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  detection_id uuid REFERENCES detections(id) ON DELETE RESTRICT,
  match_id    uuid REFERENCES matches(id) ON DELETE RESTRICT,
  capture_type text NOT NULL CHECK (capture_type IN ('screenshot','html','pdf','media','whois','other')),
  object_key  text NOT NULL,    -- S3/R2/MinIO key
  sha256      text NOT NULL,    -- hex digest
  phash       text,             -- optional
  size_bytes  bigint NOT NULL CHECK (size_bytes >= 0),
  mime_type   text,
  captured_at timestamptz NOT NULL DEFAULT now(),
  captured_by uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  state       text NOT NULL DEFAULT 'collected' CHECK (state IN ('collected','locked','verified')),
  locked_at   timestamptz,
  locked_by   uuid REFERENCES actors(id) ON DELETE RESTRICT,
  lock_reason text,
  verified_at timestamptz,
  verified_by uuid REFERENCES actors(id) ON DELETE RESTRICT,
  verification_notes text,
  metadata    jsonb NOT NULL DEFAULT '{}'::jsonb,
  UNIQUE (org_id, sha256)
);

-- Deny any updates once locked or verified (immutability boundary)
CREATE OR REPLACE FUNCTION deny_updates_on_immutable_evidence()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.state IN ('locked','verified') THEN
    RAISE EXCEPTION 'Evidence % is immutable in state %', OLD.id, OLD.state;
  END IF;
  RETURN NEW;
END;
$$;

CREATE TRIGGER trg_deny_update_immutable_evidence
BEFORE UPDATE ON evidence_objects
FOR EACH ROW
EXECUTE FUNCTION deny_updates_on_immutable_evidence();

-- Evidence bundles for notices (outbox artifacts can reference package)
CREATE TABLE evidence_packages (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  matter_id   uuid NOT NULL REFERENCES matters(id) ON DELETE RESTRICT,
  created_by  uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  created_at  timestamptz NOT NULL DEFAULT now(),
  state       text NOT NULL DEFAULT 'collected' CHECK (state IN ('collected','locked','verified')),
  locked_at   timestamptz,
  locked_by   uuid REFERENCES actors(id) ON DELETE RESTRICT,
  verified_at timestamptz,
  verified_by uuid REFERENCES actors(id) ON DELETE RESTRICT
);

CREATE TABLE evidence_package_items (
  package_id  uuid NOT NULL REFERENCES evidence_packages(id) ON DELETE RESTRICT,
  evidence_id uuid NOT NULL REFERENCES evidence_objects(id) ON DELETE RESTRICT,
  created_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (package_id, evidence_id)
);

-- =========================
-- Notices (draft -> in_review -> approved -> send_intent_created -> sent)
-- =========================
CREATE TABLE notices (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  matter_id   uuid NOT NULL REFERENCES matters(id) ON DELETE RESTRICT,
  detection_id uuid REFERENCES detections(id) ON DELETE RESTRICT,
  match_id    uuid REFERENCES matches(id) ON DELETE RESTRICT,
  provider_id uuid REFERENCES providers(id) ON DELETE RESTRICT,
  provider_version_id uuid REFERENCES provider_versions(id) ON DELETE RESTRICT,
  evidence_package_id uuid REFERENCES evidence_packages(id) ON DELETE RESTRICT,
  state       text NOT NULL DEFAULT 'draft'
                CHECK (state IN ('draft','in_review','approved','send_intent_created','sent','rejected','failed','withdrawn','actioned')),
  created_by  uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  created_at  timestamptz NOT NULL DEFAULT now(),
  approved_by uuid REFERENCES actors(id) ON DELETE RESTRICT,
  approved_at timestamptz,
  sent_at     timestamptz,
  actioned_at timestamptz,
  failure_reason text
);

-- Notice body is versioned; approved ties to a specific version hash
CREATE TABLE notice_versions (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id      uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  notice_id   uuid NOT NULL REFERENCES notices(id) ON DELETE RESTRICT,
  version_no  integer NOT NULL CHECK (version_no >= 1),
  body_text   text NOT NULL,
  body_sha256 text NOT NULL,
  created_by  uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  created_at  timestamptz NOT NULL DEFAULT now(),
  UNIQUE (notice_id, version_no)
);

-- Outbox artifacts created at "press-send" boundary (send intent)
CREATE TABLE send_intents (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  notice_id      uuid NOT NULL REFERENCES notices(id) ON DELETE RESTRICT,
  created_by     uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  created_at     timestamptz NOT NULL DEFAULT now(),
  channel        text NOT NULL CHECK (channel IN ('email','webform','api','postal','other')),
  destination    text NOT NULL, -- email or URL etc.
  outbox_bundle_key text,       -- where generated artifacts live (pdf, json, etc.)
  bundle_sha256  text,          -- hash of outbox artifacts bundle
  status         text NOT NULL DEFAULT 'created' CHECK (status IN ('created','executed','cancelled'))
);

-- Human confirms send by attaching receipt evidence/ticket id
CREATE TABLE send_confirmations (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  send_intent_id uuid NOT NULL REFERENCES send_intents(id) ON DELETE RESTRICT,
  confirmed_by   uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  confirmed_at   timestamptz NOT NULL DEFAULT now(),
  provider_ticket text,
  receipt_evidence_id uuid REFERENCES evidence_objects(id) ON DELETE RESTRICT,
  notes         text
);

-- Enforce: Evidence must be locked or verified before approval.
-- Enforce: Approval requires approved_by/approved_at.
CREATE OR REPLACE FUNCTION enforce_notice_approval_gates()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  pkg_state text;
BEGIN
  IF NEW.state = 'approved' AND OLD.state <> 'approved' THEN
    IF NEW.evidence_package_id IS NULL THEN
      RAISE EXCEPTION 'Cannot approve notice % without evidence package', NEW.id;
    END IF;

    SELECT state INTO pkg_state FROM evidence_packages WHERE id = NEW.evidence_package_id;
    IF pkg_state NOT IN ('locked','verified') THEN
      RAISE EXCEPTION 'Cannot approve notice %: evidence package must be locked/verified', NEW.id;
    END IF;

    IF NEW.approved_by IS NULL OR NEW.approved_at IS NULL THEN
      RAISE EXCEPTION 'Cannot approve notice %: approved_by and approved_at required', NEW.id;
    END IF;
  END IF;

  RETURN NEW;
END;
$$;

CREATE TRIGGER trg_enforce_notice_approval_gates
BEFORE UPDATE ON notices
FOR EACH ROW
EXECUTE FUNCTION enforce_notice_approval_gates();

-- Enforce: "press-send" boundary must create send_intent before sent.
CREATE OR REPLACE FUNCTION enforce_send_intent_before_sent()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  intent_count integer;
BEGIN
  IF NEW.state = 'sent' AND OLD.state <> 'sent' THEN
    SELECT count(*) INTO intent_count FROM send_intents WHERE notice_id = NEW.id AND status IN ('created','executed');
    IF intent_count = 0 THEN
      RAISE EXCEPTION 'Cannot mark notice % as sent without send_intent (press-send boundary)', NEW.id;
    END IF;
  END IF;
  RETURN NEW;
END;
$$;

CREATE TRIGGER trg_enforce_send_intent_before_sent
BEFORE UPDATE ON notices
FOR EACH ROW
EXECUTE FUNCTION enforce_send_intent_before_sent();

-- =========================
-- Counter-notice + Escalation (minimal)
-- =========================
CREATE TABLE counter_notices (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  notice_id      uuid NOT NULL REFERENCES notices(id) ON DELETE RESTRICT,
  received_at    timestamptz NOT NULL DEFAULT now(),
  received_via   text CHECK (received_via IN ('email','webform','api','other')),
  body_text      text,
  metadata       jsonb NOT NULL DEFAULT '{}'::jsonb,
  restoration_deadline date,
  status         text NOT NULL DEFAULT 'received'
                  CHECK (status IN ('received','validated','rejected','accepted','restored','escalated')),
  handled_by     uuid REFERENCES actors(id) ON DELETE RESTRICT,
  handled_at     timestamptz
);

CREATE TABLE escalations (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id         uuid NOT NULL REFERENCES orgs(id) ON DELETE RESTRICT,
  matter_id      uuid NOT NULL REFERENCES matters(id) ON DELETE RESTRICT,
  notice_id      uuid REFERENCES notices(id) ON DELETE RESTRICT,
  escalation_type text NOT NULL CHECK (escalation_type IN ('repeat_infringer','counsel_letter','subpoena_prep','litigation_hold','other')),
  status         text NOT NULL DEFAULT 'open' CHECK (status IN ('open','in_progress','closed','abandoned')),
  created_by     uuid NOT NULL REFERENCES actors(id) ON DELETE RESTRICT,
  created_at     timestamptz NOT NULL DEFAULT now(),
  notes          text
);

-- =========================
-- Audit Trail (append-only)
-- =========================
CREATE TABLE audit_events (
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

CREATE TRIGGER trg_no_update_audit_events
BEFORE UPDATE OR DELETE ON audit_events
FOR EACH ROW
EXECUTE FUNCTION deny_mutation_audit_events();

-- =========================
-- Indexes (sane defaults)
-- =========================
CREATE INDEX idx_matters_org_client ON matters(org_id, client_id);
CREATE INDEX idx_works_org_matter ON works(org_id, matter_id);
CREATE INDEX idx_detections_org_state ON detections(org_id, state);
CREATE INDEX idx_matches_detection ON matches(detection_id);
CREATE INDEX idx_evidence_org_state ON evidence_objects(org_id, state);
CREATE INDEX idx_notices_org_state ON notices(org_id, state);
CREATE INDEX idx_notice_versions_notice ON notice_versions(notice_id);
CREATE INDEX idx_send_intents_notice ON send_intents(notice_id);
CREATE INDEX idx_audit_org_entity ON audit_events(org_id, entity_type, entity_id);

COMMIT;
