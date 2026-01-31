# LL Frontend States + Error Handling (Module 01)

This defines app-level state behavior and graceful degradation for missing endpoints.

## Global Auth / Tenant Safety

- Every request uses `Authorization: Bearer <RAW_API_KEY>`.
- Treat 401/403/404 as **“Not authorized”**.
- Never display entity details if 403/404 occurs.
- Redirect to `/settings` on any auth error.

## Loading States

- Use skeleton loaders for list/detail
- Disable buttons during POST/PATCH

## Empty States

- Detections list empty → “No detections found. Create one.”
- Matches section empty → “No matches created in this session.”

## Error States

- 400/422 → show inline validation details
- 500/network → show generic banner + retry

## Empty States

- Matches list empty: show “No matches yet.”
- Artifacts list empty: show “No artifacts yet.”
- Audit timeline empty: show “No audit events yet.”

## Audit-first Rules

- Whenever an action changes state or decision, show confirmation modal and require rationale.
- After success, show toast: “Recorded and auditable.”

## Client-side Filtering

- Detections filters are client-side only; show small helper text.
