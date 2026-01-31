# State Machines

## Core lifecycles
- Evidence: `collected` -> `locked` -> `verified`
- Notice: `draft` -> `in_review` -> `approved` -> `sent`
- Notice approvals now require immutable `legal_assertions` (standing basis + good-faith checklist) before attorney sign-off, and any fair-use risk must be accompanied by a recorded override; the `approved` transition fires `LEGAL_ASSERTIONS_RECORDED`, `FAIR_USE_OVERRIDE_LOGGED`, and, if applicable, `REPEAT_INFRINGER_THRESHOLD_REACHED` audit events.
- Repeat-infringer alerts annotate notices with a `repeat_infringer_alert` payload when the same provider/identity pair has reached the statutory threshold so attorneys can escalate while the system stays read-only on downstream actions.

## Web hunter flow
- Hunter job (seed URLs + query terms) -> discovery intake -> matching signals -> attorney review

## Send Button Legal Boundary
Manual transmission (including CAPTCHA/web forms) is intentional and non-negotiable. The system
stops automation at `press-send` so that a human operator performs the actual submission and
the law firm can control the exact moment and method of delivery.

Legal distinction enforced by the workflow:
- Intent: `press-send` records the decision to transmit and generates immutable outbox artifacts.
- Execution: human operators transmit manually using those artifacts (email/web forms/CAPTCHA).
- Confirmation: `confirm-send` records receipt evidence and marks the notice as sent.

Send boundary fragment:
```
approved -> send_intent_created -> sent
```

## Counter-notice lifecycle
- Counter-reporting begins as soon as the counter-notice is received; validation (`COUNTER_NOTICE_VALIDATED`) confirms the required fields (`alleged_infringer`, `statements`, signature) before the record enters the `received` state.
- Forwarding to the original rights holder (`forwarded_to_rightsholder`) computes and stores a 10–14 business day `restoration_window`, logs `COUNTER_NOTICE_FORWARDED` and `DEADLINES_COMPUTED`, and starts the statutory clock that ends in either manual restoration (`allow_restoration`) or additional attorney actions (`litigation_hold`, `request_more_info`, `closed`).
- Restoration readiness and escalation status are visible through the counter notice state plus the audit trail, which already captures the attorney decisions that follow.
