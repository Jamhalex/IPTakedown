# Court Readiness (US DMCA §512)

This system is designed to support US DMCA takedown workflows with human legal review and immutable records. It prepares artifacts and guardrails; attorneys decide whether any notice is sent.

## Enforcement of Legal Controls

- Human-in-the-loop review: Notices move through draft → in_review → approved → sent, and sending is blocked unless an attorney approval is recorded (approved state plus `approved_by`).
- Good-faith belief documentation: Every notice requires a recorded good-faith belief statement (`statements.good_faith_belief`) and a documented investigation checklist (`legal_assertions.good_faith_checklist`).
- Provider validation: Provider routing must be confirmed or explicitly overridden with a reason; authority references are validated against the rights registry before notice generation.
- Counter-notice handling: Counter-notices are recorded, validated for completeness, and—when received—automatically create statutory reinstatement deadlines (10–14 business days by default).
- Repeat infringer policy support (§512(i)): Approved/sent notices increment a repeat infringer counter per provider/location; threshold events are logged for policy escalation.

## Evidence Integrity and Auditability

- Append-only data model: Audit events are stored in append-only logs and database tables guarded by mutation-deny triggers.
- Immutable audit logs: Update/delete attempts raise exceptions at the database layer, preserving historical state changes.
- Time-stamped decisions: Each state transition and deadline computation is recorded with an ISO-8601 timestamp.
- Actor attribution: Every approval, rejection, send confirmation, and counter-notice action includes the responsible actor identifier.
- Evidence locking: Evidence must be locked before notice approval or sending; locked evidence cannot be modified.

## Court Readiness Checklist

- Confirm attorney approval is recorded (`approved_by`) for every notice marked approved or sent.
- Verify good-faith belief statement and good-faith checklist are present and complete.
- Validate authority reference for client/work/action type before notice generation.
- Ensure provider routing is confirmed or overridden with a documented reason.
- Confirm evidence packages are locked and immutable before approval.
- Verify counter-notice receipt triggers a reinstatement deadline record and that status updates are auditable.
- Confirm audit logs are append-only and mutation-deny triggers are installed.
- Export the full notice package with audit excerpts and evidence references for the matter file.
- Record repeat infringer threshold events and related escalation decisions.
