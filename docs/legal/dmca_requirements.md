# DMCA Requirements

This document summarizes DMCA notice elements required by 17 U.S.C. 512(c)(3).

## Legal assertions
Every notice must capture a `legal_assertions` block describing the sender’s standing, the fact that a good-faith investigation (authority review, evidence capture, fair-use consideration) occurred, and whether the notice raises a fair-use risk. Fair-use risks require a documented override (actor, reason, timestamp), and the system emits `LEGAL_ASSERTIONS_RECORDED`/`FAIR_USE_OVERRIDE_LOGGED` events before approval to satisfy §512(f).

## Repeat-infringer tracking
To support §512(i), the platform tracks the number of valid notices (approved/sent/official) against each unique provider + infringing-location pair. Once the statutory threshold is reached (three notices by default), `REPEAT_INFRINGER_THRESHOLD_REACHED` records the event and the notice receives a `repeat_infringer_alert` payload so attorneys can evaluate escalation without relying on automation.

TODO: Add full statutory checklist and citations.
