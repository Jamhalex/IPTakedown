# Migration 002 - TechLaw Slice 2 Plan (Legal Container Normalization)

## 1. Scope & goals

Normalize the next legal container layer while keeping Slice 1 stable:
- client
- matter
- work
- authority

Principles:
- org_id everywhere (no cross-org reads/writes).
- Backfill safely and minimally (placeholder matter when needed).
- No enforcement automation changes; legal approval gates remain intact.
- Preserve existing MVP APIs (compat adapters if older fields are expected).

## 2. Proposed schema changes

### 2.1 Additions

1) authority (new)
- Purpose: first-class authorization to act, separate from evidence or notice state.
- Columns:
  - id uuid PK
  - org_id uuid FK -> orgs(id) ON DELETE RESTRICT
  - client_id uuid FK -> clients(id) ON DELETE RESTRICT
  - matter_id uuid FK -> matters(id) ON DELETE RESTRICT (nullable)
  - work_id uuid FK -> works(id) ON DELETE RESTRICT (nullable)
  - granted_to text (party/agent)
  - scope_notes text
  - valid_from date (nullable)
  - valid_to date (nullable)
  - status text CHECK IN ('active','inactive','revoked') DEFAULT 'active'
  - created_by_actor_id uuid FK -> actors(id) ON DELETE RESTRICT
  - created_at timestamptz DEFAULT now()
  - updated_at timestamptz DEFAULT now()
- Constraints:
  - CHECK (matter_id IS NOT NULL OR work_id IS NOT NULL)
  - CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from)
- Indexes:
  - idx_authority_org_client (org_id, client_id)
  - idx_authority_org_matter (org_id, matter_id)
  - idx_authority_org_work (org_id, work_id)
  - idx_authority_org_status (org_id, status)

2) case_event extensions (optional)
- Add event_type enums? Not required; continue with string event_type.
- Ensure case_event is append-only (already in Slice 1).

### 2.2 Upgrades to existing tables

clients
- Add columns:
  - external_ref text (optional, for legacy IDs)
  - updated_at timestamptz DEFAULT now()
- Index:
  - idx_clients_org_external_ref (org_id, external_ref)

matters
- Add columns:
  - external_ref text (optional)
  - source_type text (e.g., 'legacy_rights_registry','placeholder')
  - updated_at timestamptz DEFAULT now()
- Index:
  - idx_matters_org_external_ref (org_id, external_ref)

works
- Add columns:
  - external_ref text (optional)
  - source_type text (e.g., 'legacy_rights_registry')
  - updated_at timestamptz DEFAULT now()
- Index:
  - idx_works_org_external_ref (org_id, external_ref)

authority_grants
- Option A (preferred): keep authority_grants for compatibility and back it with authority via adapters.
- Option B: deprecate authority_grants after data migration; keep view for read compatibility.

## 3. Mapping from Module 01 data

| Legacy entity (Module 01) | New legal container target |
|---------------------------|----------------------------|
| rights registry client JSON | clients (name, status, external_ref) |
| rights registry matter JSON | matters (title, status, client_id, external_ref) |
| rights registry work JSON | works (title, work_type, matter_id, reference_url, external_ref) |
| rights registry authority JSON | authority (client_id + matter_id/work_id + granted_to + dates) |
| discovery item without matter_id | placeholder matter scoped to org + client (see backfill) |

Backfill rules:
- If a detection_event references a client but no matter_id, create a placeholder matter:
  - title: "Placeholder Matter - {client_name}" or "Placeholder Matter - {client_id}"
  - status: 'open'
  - source_type: 'placeholder'
  - link detection_event.matter_id to placeholder
- If a detection_event has no client mapping, do NOT invent a client; leave matter_id null and log.

## 4. Write path refactors

- Discovery ingestion (engine/discovery):
  - When a discovery item includes client_id but no matter_id, lookup or create placeholder matter.
  - Persist matter_id on the discovery record and the detection_event.
  - Emit case_event: "matter.placeholder_created" with actor attribution and reason.

- Matching (engine/matching):
  - Ensure works are looked up with org_id + matter_id scoping.
  - When match created, include work_id from normalized works table (already in Slice 1).

- Authority management (engine/rights_registry or new engine/authority_store):
  - Introduce create/update helpers that write authority rows and emit case_event events:
    - authority.created
    - authority.updated
    - authority.revoked

## 5. Read compatibility strategy

- Keep JSONL rights registry as the source for MVP APIs but add adapters:
  - If endpoints ask for "authority_id", map to authority row if present; else map legacy authority_grants.
  - Provide read-through mapping that populates external_ref fields to maintain legacy IDs.

- Add helper queries with org_id scoping for:
  - list_clients, list_matters, list_works, list_authorities

## 6. Tests to add

Integration (Postgres, gated on DATABASE_URL):
- Matter scoping:
  - Create client in org A + placeholder matter, ensure org B cannot read it.
- Work linkage:
  - Create work under matter in org A, ensure match creation references correct work_id.
- Authority lifecycle:
  - Create authority, verify authority row + case_event emitted with actor_id.
- Backfill behavior:
  - Create detection_event without matter_id but with client_id; run placeholder creation and verify matter_id set.

Unit (JSONL-based):
- Compatibility adapter returns legacy fields for existing API responses.

## 7. Rollback approach

- Drop authority table and newly added indexes.
- Remove external_ref/source_type columns if added (or leave null-safe columns in place if rollback risk is higher).
- Revert any new case_event types only at the app layer (leave existing rows intact).

## 8. Safety checklist

- All writes require explicit org_id + actor_id.
- No changes to notice approval, send flows, or legal approval gates.
- Avoid data deletion; backfill is additive and reversible.
