# SJ LAW FIRM - DMCA Enforcement Platform (Scaffold)

## Purpose
This repository scaffolds a DMCA enforcement platform for SJ LAW FIRM. It focuses on auditability,
determinism, and safety gates. Detections are not legal conclusions.

## Non-Negotiable Principle
No notice is sent without human legal approval and locked evidence.

## Quickstart
- Run tests: `python3 -m unittest`
- Resolve a provider: `python3 -m engine resolve https://example.com/path`
- Build a notice: `python3 -m engine build-notice path/to/input.json`

## Module 2: Discovery (Candidate Intake)
Discovery collects candidate URLs for attorney review and later matching. It records potential
infringement candidates only and does not make infringement determinations.

### Assisted Search (review-only)
- Attorneys can paste curated search results (JSON list of URLs) into the new `assisted-search`
  command, which stores discovery candidates without crawling or scraping any site.
- No automated submissions, no crawling, no scraping; only review-driven intake.

### Web Hunter (seeded discovery)
- Provide a curated list of seed URLs for the hunter to scan; it finds outbound links, stores snapshot evidence, and stores discovery candidates for attorney review.
- The hunter is review-only: it looks only at human-provided seeds, never automates submission, and respects the manual send/CAPTCHA boundary.
- Run a job: 
  `python3 -m engine web-hunt-run --work-id <work> --matter-id <matter> --client-id <client> --actor-id <uuid> --seed-url https://example.com/page --query-term "example work" --base-dir ./data`
- List past jobs: `python3 -m engine web-hunt-list --base-dir ./data [--job-id <id>]`
- Export a job summary for UI review: `python3 -m engine web-hunt-export --job-id <id> --base-dir ./data`
- Auto-lock evidence with `--auto-lock-evidence` or lock manually later via `evidence_engine`.
- Restrict candidate domains with `--domain-allowlist <domain>` (repeat flag as needed).

### Web Hunter (manual paste)
- A human copies page text (or HTML) and runs `web-hunt` with a paste file.
- The system stores the pasted text as evidence and extracts candidate URLs for discovery review.
- No crawling, no scraping, no CAPTCHA bypass.

### Sergio Mode (lawyer summary)
- The UI and CLI use `sergio-status` to get a single JSON summary for a notice/matter.
- It reports state, readiness, evidence locking, authority health, routing, intent status, and a next action recommendation.
- The command is read-only and does not fetch or mutate external resources: `python3 -m engine sergio-status --notice-id <id> --actor-id <uuid> --base-dir <path>`.

CLI examples:
- Add candidate: `python3 -m engine add-discovery --url "https://example.com/path" --source "manual" --actor-id <uuid>`
- List candidates: `python3 -m engine list-discovery --status discovered --domain example.com`
- Update status: `python3 -m engine set-discovery-status --item-id <uuid> --status in_review --actor-id <uuid>`

Matching and evidence linkage arrive in Module 3.

## Module 3: Matching (Confidence Signals)
Matching computes deterministic similarity signals between registered works and discovery items.
It provides confidence scores only and never makes infringement decisions.

CLI example:
- Compute a match: `python3 -m engine compute-match --work-id <uuid> --item-id <uuid> --actor-id <uuid>`

Interpretation:
- Scores reflect signal overlap (domain, identifiers, title keywords). High-confidence matches are
  advisory only and should be reviewed by attorneys before any evidence or notice actions.

## Module 4: Evidence Engine (Immutable Records)
Evidence records capture artifact references and integrity hashes with immutable locks. Evidence is
never auto-captured and must be added manually.

Example flow:
- Add evidence: `python3 -m engine add-evidence --kind screenshot --source-type manual_upload --source-ref "/path/file.png" --actor-id <uuid>`
- Lock evidence: `python3 -m engine lock-evidence --evidence-id <uuid> --actor-id <uuid>`
- Verify evidence: `python3 -m engine verify-evidence --evidence-id <uuid> --actor-id <uuid>`

Approval and sending require locked evidence.

## Manual Override (Ambiguous Provider)
If a domain resolves to multiple providers or is unknown, a manual override with a non-empty reason
is required before building a submission payload. Example `override.json`:

```json
{
  "actor_id": "33333333-3333-3333-3333-333333333333",
  "reason": "Domain maps to a known subsidiary; confirmed via internal registry review.",
  "selected_provider_id": "google",
  "selected_submission_method": "email",
  "timestamp": "2026-01-20T12:00:00Z"
}
```

Use it with:
`python3 -m engine resolve https://example.com --override override.json`

## Provider Registry Index
`registry/providers/index.json` is a generated performance index and is not authoritative.
Authoritative provider records live in individual JSON files under `registry/providers/*.json`.

## Counter-Notice Handling (Step 4)
Counter notices are validated before they leave the platform; `COUNTER_NOTICE_VALIDATED` records the intake audit, and only after the complete record (with alleged infringer, statements, and signature) reaches the `received` state can attorneys forward the notice to the original sender.

Forwarding (`update_counter_notice`) now always computes a 10-14 business day `restoration_window` from the forwarding timestamp, logs `COUNTER_NOTICE_FORWARDED`/`DEADLINES_COMPUTED`, and makes it easy to monitor the statutory deadline window without guessing whether weekends count.

Deadlines still respect provider policy (`constraints.deadline_policy`), but the default is business days unless a provider explicitly opts for calendar counting. See the `restoration_window` metadata on each counter notice for `earliest_at`/`latest_at` values and `estimated_from`.

CLI examples:
- Add counter notice: `python3 -m engine add-counter --notice-id <id> --input counter.json --actor-id <uuid>`
- Forward to rightsholder: `python3 -m engine forward-counter --counter-id <id> --at 2026-01-20T12:00:00Z --actor-id <uuid>`
- Compute deadlines: `python3 -m engine compute-deadlines --counter-id <id> --actor-id <uuid>`
- Set escalation: `python3 -m engine set-escalation --counter-id <id> --action litigation_hold --actor-id <uuid>`

## Pre-Notice Legal Assertions (Section 512(f))
Every DMCA notice must pack a structured `legal_assertions` block documenting standing, a good-faith checklist (authority confirmed, evidence reviewed, and fair-use considered), and a fair-use risk flag. The builder emits `LEGAL_ASSERTIONS_RECORDED` and, when a risk is flagged, `FAIR_USE_OVERRIDE_LOGGED` so overrides are auditable before the attorney ever clicks approve. A notice cannot leave `in_review` without this block, and `approve_notice` enforces the checklist plus any required override before marking `approved`.

## Repeat-Infringer Support (Section 512(i))
The platform counts valid notices (approved/sent/official) for each provider + infringing location pair and stamps flags on the first notice that reaches the configured threshold (currently three). When that threshold is hit, `REPEAT_INFRINGER_THRESHOLD_REACHED` appears in the audit log and `repeat_infringer_alert` is persisted with the provider, locations, and cumulative count. Attorneys can then escalate manually; the system never terminates service automatically.

## Step 6: Manual Transmission & Receipts
Manual transmission (including CAPTCHA/web forms) is required; the system stops at intent and never
performs automated delivery.

Canonical send button flow:
- Start from an approved notice.
- Run `python3 -m engine press-send --notice-id <id> --actor-id <uuid>` to create a send intent and outbox artifacts.
- Humans transmit manually using `data/outbox/<send_id>/` and capture a receipt or confirmation reference.
- Run `python3 -m engine confirm-send --send-id <id> --actor-id <uuid> --receipt-json '<json>'` to record confirmation and mark the notice as sent.

Supporting tools:
- `python3 -m engine record-observation` captures post-send status without crawling or scraping.
- Rate limiting blocks accidental provider spam based on audit log history.

## Step 7: Ops Dashboard & Reporting
Ops aggregates read-only data into queues, KPIs, and reports for attorney and ops prioritization.

Examples:
- Dashboard: `python3 -m engine dashboard --format text`
- Export reports: `python3 -m engine export-reports --format csv --outdir reports`

Queues identify who should act next (attorney review, approvals, receipts, counter-notice deadlines),
while KPIs summarize cycle times and workload by provider.

## Folder Guide
- `adapters/`: Adapter interfaces and provider-specific implementations.
- `data/`: Append-only audit log storage.
- `docs/`: Architecture, legal, and workflow documentation.
- `engine/`: Core resolution, notice building, and audit logging logic.
- `evidence/`: Evidence capture, locking, and verification placeholders.
- `registry/`: Provider registry entries and snapshot storage.
- `schemas/`: Canonical schemas and adapter contract artifacts.
- `scripts/`: Local utility stubs (no network calls).
- `tests/`: Unittest-based safety gate coverage.

## Lawyer Interface (Local UI)
The Lawyer Interface is a local-only web UI that wraps the existing engine. It binds to
`127.0.0.1` by default and never performs outbound delivery or CAPTCHA bypasses. Manual
transmission remains mandatory.

Run locally:
- `python3 -m ui.app`
- Optional base dir override: `UI_BASE_DIR=/path/to/data python3 -m ui.app`

Default data location (installed app):
- Windows: `%APPDATA%/IPTakedown`
- macOS: `~/Library/Application Support/IPTakedown`
- Linux: `~/.local/share/IPTakedown` (or `$XDG_DATA_HOME/IPTakedown`)

### Web Hunt Provider Search (advisory-only)
The Hunt UI can call a configured search provider to surface leads. Results are advisory only and
do not create evidence or notices without explicit attorney review and manual capture.

Environment variables:
- `SEARCH_PROVIDER` (default `none`, options: `none|bing|serpapi`)
- `SEARCH_RATE_LIMIT_PER_MINUTE` (default `15`)
- `SEARCH_RATE_LIMIT_BURST` (default `5`)
- `BING_API_KEY` (optional, enables Bing provider)
- `BING_ENDPOINT` (optional, default `https://api.bing.microsoft.com/v7.0/search`)
- `BING_MARKET` (default `en-US`)
- `SERPAPI_API_KEY` (optional, enables SerpAPI provider)

Search calls write append-only logs to `data/rights/search_events.jsonl` with minimal metadata and
SHA-256 payload hashes. Raw provider payloads are not stored by default.

How to use (once merged)

Automatic real search (SerpAPI)
  export SEARCH_PROVIDER=serpapi
  export SERPAPI_API_KEY="TU_KEY"
  ./scripts/run_ui.sh   # or python run_desktop.py if using Desktop

In the UI:
  - Open a client -> "Busqueda en linea"
  - Click Run / Submit
  - It generates:
    - Search Report
    - Candidates
    - Stored under data/rights/*.jsonl

No-pay / no-keys mode:
  export SEARCH_PROVIDER=none
  ./scripts/run_ui.sh
  Behavior remains manual and unchanged.

Guardrails recommended from day 1
  SEARCH_MAX_QUERIES=12
  SEARCH_MAX_RESULTS_PER_QUERY=10
  SEARCH_RATE_LIMIT_RPM=30
  Fixed disclaimer in UI and exports

Also note:
- No automated enforcement; attorney approval required.

Workflow reminder:
- Use the UI to press-send (intent + outbox artifacts).
- Humans transmit manually using outbox files.
- Paste receipt JSON to confirm-send and lock in a final confirmation banner.

## Desktop App (Lawyer UI)
The new Lawyer UI is a PySide6 desktop shell that guides attorneys through the canonical
workflow without touching a terminal. It stores data under `platformdirs.user_data_dir("IPTakedown", "SJLawFirm")`
so no repository artifacts are modified.

Run locally:
- `pip install -r requirements-desktop.txt`
- `python run_desktop.py`

Build:
- `./scripts/build_desktop_linux.sh` (requires PyInstaller; see `requirements-desktop.txt`)
- The PyInstaller spec bundles the `app/`, `engine/`, `adapters/`, `registry/`, `schemas/`, and `docs/`
  directories while keeping the runtime data in the user's platform-specific folder.

Default data location:
- On Linux: `~/.local/share/IPTakedown` (or `$XDG_DATA_HOME/IPTakedown`)
- On macOS: `~/Library/Application Support/IPTakedown`
- On Windows: `%APPDATA%/IPTakedown`

The desktop UI follows the manual send policy: press send to doctor an outbox, transmit manually,
then paste receipt JSON into Confirm Send before the notice is marked as sent.

## Desktop App (Sergio Mode)
Sergio Mode is a one-click desktop shell that launches the local UI in the background and
opens a window automatically. It never sends anything outbound; it only prepares artifacts
and records confirmations.

Linux build (Tauri + PyInstaller):
- `./scripts/build_desktop.sh`

Windows packaging notes:
- Build the Python sidecar with PyInstaller: `py -m PyInstaller --onefile --name sergio_boot ui/desktop_boot.py`
- Copy `sergio_boot.exe` into `desktop/tauri/src-tauri/` before running `cargo tauri build`.
- The app data directory defaults to `%APPDATA%\\IPTakedown`.

## Sergio Quick Start
- `python3 -m engine sergio-ui`
