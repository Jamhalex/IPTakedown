# LL Frontend Navigation + IA (Module 01)

This IA is locked to the MVP scope (Detections + Matches) and the **current backend contract**.

## Left Nav (MVP)

- **Detections** → `/detections`
- **Create Detection** → `/detections/new`
- **Settings** → `/settings`

Notes:
- No global Audit page until `/api/case-events` exists.
- Clients/Matters/Notices are excluded from MVP nav (can be added later).

## Routes

- `/settings` — API Base URL + API Key storage
- `/detections` — Detections list
- `/detections/new` — Create detection
- `/detections/:id` — Detection detail (with match creation + local/session list)

## Auth Gate

Global rule:
- If `apiKey` missing → redirect to `/settings`.
- If 401/403 from any request → redirect to `/settings` and show “Not authorized”.
