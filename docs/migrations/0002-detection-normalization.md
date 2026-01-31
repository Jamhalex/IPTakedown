# Migration 0002 – Detection Normalization & Audit Spine

## 1. Summary

- Introduce the TECHLAW “Legal OS” spine for tenancy + audit (`case_event`) and the detection subsystem (`detection_event`, `detection_artifact`, `match`).
- These tables are additive so Module 01 can start writing into the normalized schema without ripping out existing records. The downstream refactor will incrementally backfill the new tables from `detections`, `matches`, and `evidence_objects`.

## 2. New schema

- **case_event** – append-only record of every workflow state change. Key columns: `org_id`, `matter_id`, `entity_type/entity_id`, `event_type`, `payload_json`, `actor_id`.
- **detection_event** + **detection_artifact** – capture detection metadata, state, source, and the supporting artifacts. Enforce tenancy via foreign keys to `orgs`/`actors`/`matters`.
- **match** – links detection events to a work; stores confidence, decision state, rationale, and who decided. Includes tenancy + detection references for future dashboards.

ERD fragment (ASCII):
```
orgs ─┬─ detection_event ─┬─ detection_artifact
      │                   └─ match ── works
      └─ actors (via created_by_actor_id)
```

## 3. Mapping from Module 01

| Existing table | New target |
|----------------|------------|
| `detections`   | `detection_event` (source_type/state/notes → new columns) |
| `matches`      | `match` (confidence/method → same; `decision_state` adds explicit pending/accepted/rejected states) |
| `evidence_objects` | will eventually feed artifacts; for now the new tables will be populated when we refactor the detection-to-evidence pipeline. |
| Audit entries stored in `audit_events` remain; `case_event` will duplicate workflow knowledge plus future event types. |

## 4. Immediate code refactors (next steps)

1. Detection ingestion flow (`engine/discovery`, `engine/matching`, `engine/audit_logger`):
   - When a detection is created/updated, insert a row in `detection_event` + case_event logging the new state.
   - When matches are computed, insert into the `match` table (and emit `case_event`).
2. Provide helper to look up org-scoped actors and enforce `org_id` filters when reading detection/match data.
3. Update `engine/ops_index`, `engine/work_queues`, and any dashboards to read from `detection_event`/`match` once available.
4. Add service-layer wrappers around `case_event` insertions to keep state transitions auditable.

## 5. Testing plan

- **Tenant isolation**: add unit tests that create two orgs and verify detection queries filtered by `org_id` only return the correct rows.
- **Case events**: each detection match state transition test should assert a `case_event` insert was created with the right `entity_type` and `actor_id`.
- **Detection state validation**: ensure `detection_event.state` respects the new ENUM and rejects invalid transitions.

## 6. Next steps

1. Backfill existing `detections`/`matches` into the new tables (staged script).
2. Refactor evidence/notice flows to depend on `detection_event` + `case_event`.
3. Expand tests/documentation for the broader normalization rollout.
