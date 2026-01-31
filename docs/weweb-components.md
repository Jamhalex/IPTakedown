# WeWeb Component Specs — TECHLAW Module 01

These are minimal component specs to make the WeWeb build consistent and fast.

## 1) API Key Gate

Purpose: Block app access unless `apiKey` is set.

Props / Data:
- `apiKey` (string from secure storage)
- `redirectPath` (default: `/settings`)

Behavior:
- If `apiKey` is empty → redirect to `redirectPath`
- Else render child content

Events:
- `onMissingKey` (optional hook to log or show banner)

## 2) Error Banner

Purpose: Centralized error display with auth redirect behavior.

Props / Data:
- `error` (object: `{ status, message }`)
- `isVisible` (boolean)

Behavior:
- If `status` is 401/403 → route to `/settings` and show “Not authorized”
- If `status` is 400/422 → show validation message
- For network/unknown → show retry message

Events:
- `onRetry` (trigger last request)
- `onDismiss`

## 3) State Badge

Purpose: Visual state for detections.

Props / Data:
- `state` (string: `new|triaged|confirmed|false_positive|ignored`)

Behavior:
- Renders color + label
- Unknown values render as “unknown”

Events:
- None

## 4) Confidence Pill

Purpose: Display confidence from 0–1 as percent.

Props / Data:
- `confidence` (number)

Behavior:
- Display `Math.round(confidence * 100)%`
- Clamp to [0, 100]

Events:
- None

## 5) Audit Timeline

Purpose: Render case events when endpoint exists.

Props / Data:
- `events` (array of `case_event` objects)
- `isAvailable` (boolean)

Behavior:
- If `isAvailable` false → show “Audit log unavailable (backend endpoint not available)”
- Else render event list (created_at, event_type, actor_id, payload_json)

Events:
- `onRefresh` (optional; re-fetch timeline)
