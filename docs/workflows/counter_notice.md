# Counter Notice Workflow

Counter notices are tracked separately and must not delete prior legal history. The workflow mirrors 17 U.S.C. §512(g) so every transition and deadline is auditable:

1. **Intake → Validation.** Complaints create a record in the `received` bucket once completeness is confirmed; before forwarding the mailer calls `COUNTER_NOTICE_VALIDATED` which freezes the counter notice, stamps `validated_at`, and prevents rework until an attorney reviews the resulting dataset.
2. **Forwarding → Restoration window.** Sending the counter-notice to the original sender (`forwarded_to_rightsholder`) always computes a 10–14 business day `restoration_window` and emits `COUNTER_NOTICE_FORWARDED` plus `DEADLINES_COMPUTED`. The clock bases itself on the forwarding timestamp so weekends are automatically skipped; holiday calendars are applied when available (defaulting to US federal holidays) and the window value lives inside the counter notice.
3. **Attorney decision states.** Once forwarded, pipeline moves into `awaiting_attorney_decision`; attorneys may transition to `litigation_hold`, `allow_restoration`, `request_more_info`, or `closed` while recording the reasoning in audit events (`LITIGATION_HOLD_SET`, `ALLOW_RESTORATION_DECIDED`, etc.).
4. **Restoration ready / escalation tracking.** The `restoration_window` metadata is used by dashboards to flag when the earliest/latest deadlines approach; no automated reinstatement occurs until an attorney selects `allow_restoration`, but the system still records the statutory clock so the firm can demonstrate compliance.

Every action logs the actor, timestamp, and before/after states to maintain the immutable legal trail required by DMCA.
