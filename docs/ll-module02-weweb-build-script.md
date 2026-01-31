# LL Module 02 WeWeb Build Script — Click-by-Click (Clients → Matters → Notices)

This build script implements Module 02 using **existing backend endpoints only**.
Auth uses **Authorization: Bearer <RAW_API_KEY>** only. No hardcoded keys.

---

## Phase 0 — Global Setup (Reuse Module 01)

### 0.1 Environment + Secure Storage
Reuse the Module 01 setup:
- Env var: `API_BASE_URL`
- Secure storage: `apiKey`, `apiBaseUrl`
- Global variables: `apiBaseUrl`, `apiKey`

### 0.2 Global Auth Gate + Error Banner
Reuse the Module 01 app load gate:
- If `apiKey` is empty → navigate to `/settings`
Reuse the global error banner for network/500 errors.

### 0.3 Route Params
Ensure routes accept params:
- `clientId`
- `matterId`
- `noticeId` (optional; only if a notice detail endpoint exists)

---

## Phase 1 — REST Requests (Data Sources)

Create these REST requests under **Data → Collections (REST)**. All requests must include:
- `Authorization: Bearer {{apiKey}}`
- `Content-Type: application/json`

### 1.1 clientsList
- Method: GET
- URL: `{{apiBaseUrl}}/api/clients`

### 1.2 mattersList
- Method: GET
- URL: `{{apiBaseUrl}}/api/matters?client_id={{route.params.clientId}}`

### 1.3 noticesList
- Method: GET
- URL: `{{apiBaseUrl}}/api/notices?matter_id={{route.params.matterId}}`

---

## Phase 2 — Pages & Routes

Create these pages:
- `/clients`
- `/clients/:clientId`
- `/clients/:clientId/matters/:matterId`
- Optional: `/notices/:noticeId` (only if a notice detail endpoint exists)

### Page A — Clients List (`/clients`)

**On Page Load**
- Trigger `clientsList`

**UI Elements**
- Search input (client-side filter by `name`)
- Table bound to filtered list
- Columns: `name`, `created_at`, `id`
  - If `name` is empty, display `(unnamed)` and show `id`

**Row Action**
- Row click → Navigate to `/clients/{{id}}`

**Errors**
- 401/403 → redirect `/settings`
- 404 → “Not found or not authorized”
- 500/network → show retry banner

---

### Page B — Client Detail + Matters (`/clients/:clientId`)

**On Page Load**
- Trigger `mattersList`

**Header**
- Client display name: `name` from the selected client; fallback to `clientId`
- Breadcrumbs: Clients → Client Name

**Matters Table**
- Bind to `mattersList.data`
- Columns: `title`, `status`, `created_at`, `id`
  - If `title` is empty, display `(untitled)` and show `id`

**Row Action**
- Row click → Navigate to `/clients/{{route.params.clientId}}/matters/{{id}}`

**Errors**
- 401/403 → redirect `/settings`
- 404 → “Not found or not authorized”
- 500/network → show retry banner

---

### Page C — Matter Detail + Notices (`/clients/:clientId/matters/:matterId`)

**On Page Load**
- Trigger `noticesList`

**Header**
- Breadcrumbs: Clients → Client → Matter
- Matter display name: `title` from list; fallback to `matterId`

**Notices Table**
- Bind to `noticesList.data`
- Columns: `provider_id`, `status`, `created_at`, `id`
  - If `provider_id` is empty, display `(unknown provider)` and show `id`
  - If `status` is missing, hide status badge

**Detail Behavior**
- If notice detail endpoint exists:
  - Row click → Navigate to `/notices/{{id}}`
- Else:
  - Row click → set `selectedNotice` local state
  - Open `DetailDrawer` bound to `selectedNotice`

**Create Notice CTA**
- Show disabled button “Create notice” with tooltip:
  - “Not available in MVP (POST not supported)”

**Errors**
- 401/403 → redirect `/settings`
- 404 → “Not found or not authorized”
- 500/network → show retry banner

---

## Phase 3 — UI States & Error Handling

Apply to all tables/lists:
- Loading slot when request is in-flight
- Empty state when `data.length === 0`
- Error slot with retry action

Routing rules:
- 401/403 → redirect `/settings`
- 404 → “Not found or not authorized”

---

## Phase 4 — Refresh Rules

- Navigation to `/clients` → run `clientsList`
- Navigation to `/clients/:clientId` → run `mattersList`
- Navigation to `/clients/:clientId/matters/:matterId` → run `noticesList`
- Closing `DetailDrawer` does **not** refetch by default
- Provide manual “Refresh” button if needed

---

## Phase 5 — Multi-Tenant Safety Guardrails

- Always scope matters by `route.params.clientId`
- Always scope notices by `route.params.matterId`
- Never combine or reuse a list from a different route param
- Reset any selected row state when route params change

