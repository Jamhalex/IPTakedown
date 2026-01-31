# LL Frontend Component Definitions — Module 01

Components are designed for WeWeb and use the **Authorization** header only.

## 1) ApiAuthGate

**Props / Data**
- `apiKey` (secure storage)
- `redirectPath` (default: `/settings`)

**Behavior**
- If `apiKey` is empty → redirect to settings
- Otherwise render children

**Events**
- `onMissingKey`

---

## 2) ErrorBanner

**Props / Data**
- `status` (number)
- `message` (string)
- `visible` (boolean)

**Behavior**
- 401/403/404 → show “Not authorized” and route to `/settings`
- 400/422 → show validation error
- network/500 → show “Something went wrong. Try again.”

**Events**
- `onRetry`
- `onDismiss`

---

## 3) StateBadge

**Props / Data**
- `state` (new|triaged|confirmed|false_positive|ignored)

**Behavior**
- Map state to color + label
- Unknown → “unknown”

---

## 4) ConfirmModalWithReason

**Props / Data**
- `title`
- `body`
- `confirmLabel`
- `reasonLabel`
- `reasonRequired` (default: true)

**Behavior**
- Disable confirm until rationale is present
- Return rationale as payload

**Events**
- `onConfirm({ reason })`
- `onCancel`

---

## 5) MatchCard

**Props / Data**
- `match` (match object)

**Behavior**
- Shows confidence pill, decision badge, rationale
- Decision buttons open ConfirmModalWithReason

**Events**
- `onAccept(matchId)`
- `onReject(matchId)`

---

## 6) MatchCreateForm

**Props / Data**
- `detectionId` (uuid)

**Behavior**
- Validates confidence in [0, 1]
- Calls POST /api/matches

**Events**
- `onCreated(match)`
- `onError(error)`

---

## 7) PlaceholderPanel

**Props / Data**
- `title`
- `message`

**Behavior**
- Static panel for empty states (no artifacts/matches/audit events)

---

## 8) LinkOut

**Props / Data**
- `href` (string)

**Behavior**
- Open in new tab
- Show warning if URL is not http/https

---

## 9) Toast/Notifier

**Props / Data**
- `message`
- `variant` (success|warning|error)

**Behavior**
- Auto-dismiss after 3–5s

**Events**
- `onDismiss`
