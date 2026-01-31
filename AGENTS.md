# IPTakedown — Codex General Rules (Americas-only / US DMCA-centric)

## 0) Scope lock (operator instruction)
- JURISDICTION_MODE = US_DMCA_AMERICAS_ONLY (Americas-only operations; US DMCA logic).
- Do NOT implement EU/UK/Canada-specific regimes.

## 1) Core governing principle (non-negotiable)
- No takedown / notice / escalation occurs without explicit human legal approval.
- Automation prepares; attorneys decide; the system records everything.

## 2) Global invariants (hard constraints)
- Org isolation enforced.
- No outbound action without attribution.
- No deletion of enforcement history.
- Evidence must be immutable once used.
- Whitelists override automation.
- Detections are not legal conclusions.

## 3) Mandatory state machines (must be enforced, not advisory)
### Detection
- new → triaged → confirmed | false_positive | ignored

### Matching rules
- Whitelisted content blocks automation.
- Low confidence requires human confirmation.
- Overrides require justification AND audit log entry.

### Evidence
- draft → final → locked
- Locked evidence cannot be edited.
- Locked evidence REQUIRED before notice approval.
- Minimum evidence types enforced.

### Notice
- draft → in_review → approved → sent → actioned | rejected | failed | withdrawn
- Attorney approval required before “sent”.
- Sent notices are immutable records.

### Counter-notice
- Must link to original notice.
- Restoration deadlines tracked (statutory).
- Escalation triggered on acceptance; attorney decision recorded.

### Audit
- Every state change logs: actor, timestamp, action, before/after state.

## 4) Roles / boundaries
- Legal outcomes: Sergio (Attorney of Record).
- Technical implementation: Johnson (Systems Architect).
- If automation efficiency conflicts with legal safety: legal safety wins.

## 5) DMCA substance + §512(f) risk guardrails (US)
- Pre-notice requires good-faith investigation; check exceptions/limitations (e.g., fair use).
- Accuracy + authority statements under penalty of perjury must be supported by evidence + standing.
- High-risk (e.g., likely fair use / low confidence) MUST trigger attorney override with written rationale + audit.

## 6) MVP boundaries (don’t expand accidentally)
- MVP excludes: litigation tooling, bulk high-volume automation, advanced ML prediction, identity graphing, watermark pipelines.

## 7) Codex behavior rules in this repo
- Prefer minimal, auditable diffs over refactors.
- Never bypass approval gates; never mutate locked evidence; never delete history/audit.
- When uncertain: choose the legally safer behavior and log the uncertainty in audit metadata.
