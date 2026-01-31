# Migration 001 - TechLaw Module 01 Normalization Slice 1

## 1. Summary

- Align Module 01 (discovery + matching) with the TechLaw spine using the existing `orgs`/`actors` tables.
- Upgrade detection and match tables to use enums, add `created_by_actor_id`, and add `pair_id` for match deduping.
- Enforce append-only behavior for `case_event` and add `role_assignments` for future access control.

## 2. Schema overview

```
orgs --- actors --- role_assignments
  |        |
  |        +--> case_event (append-only audit)
  |
  +--> detection_event --- detection_artifact
          |
          +--> match --- works
```

## 3. Schema additions and upgrades

| Table / Type | Change |
|--------------|--------|
| `role_assignments` | New table for org-scoped roles with optional scope targeting. |
| `detection_event` | `state` moved to `detection_state` enum. |
| `detection_artifact` | Adds `created_at` and `created_by_actor_id`; FK to detection now uses `ON DELETE RESTRICT`. |
| `match` | Adds `pair_id`, `created_by_actor_id`, enum `decision_state`, and org-scoped indexes. |
| `case_event` | Enforced append-only behavior via trigger; new indexes for org + entity lookups. |
| `detection_state`, `match_decision` | New enums for detection and match lifecycles. |

Key invariants:
- `org_id` is present on every new table and used in all access paths.
- `case_event` is append-only (updates/deletes blocked by trigger).
- `match.confidence` stays within `[0, 1]`.
- Foreign keys are `ON DELETE RESTRICT` to avoid accidental cascades.

## 4. Mapping from Module 01 data

| Legacy artifact | New target |
|-----------------|------------|
| discovery JSONL | `detection_event` (source info, state, notes) + `detection_artifact` (discovery URL). |
| matching JSONL  | `match` (confidence, method, pair_id, decision state, rationale). |
| `audit_events` log | `case_event` entries for `detection.*` and `match.*` state transitions. |

Backfill note: the normalization layer writes new rows on every discovery/match action; historical data can be rehydrated later from JSONL sources.

## 5. Rollout plan (dual-write)

1. Apply migrations in order: `0001_init.sql`, `0002_detection_normalization.sql`, then `0003_techlaw_slice1.sql`.
2. Set `DATABASE_URL` for services that should emit normalized rows and case events.
3. Keep JSONL storage in place while the new tables are populated (dual-write). No legacy reads are removed yet.
4. Monitor `case_event` and `detection_event` counts to confirm normalization coverage.

## 6. Rollback steps

1. Run the rollback block in `db/schema/0003_techlaw_slice1.sql` to drop new indexes/triggers, remove `role_assignments`, and revert enums/columns.
2. Continue running on the `0002` schema until the migration can be re-applied.

## 7. Testing and validation

- Integration tests cover org isolation, case-event emission, match decisions, and confidence bounds (see `tests/integration`).
- Run with a configured Postgres DSN: `DATABASE_URL=postgres://... python3 -m unittest`.
- Without `DATABASE_URL` or `psycopg2`, the integration tests are skipped and unit tests still pass.

## 8. Known limitations

- `psycopg2` and Flask remain optional dependencies; TechLaw persistence and HTTP routes are disabled when they are missing.
- No automated backfill is included in Slice 1; historical data remains in JSONL until a dedicated script is added.
