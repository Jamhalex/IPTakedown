# LL Module 02 QA Runbook — Clients → Matters → Notices

This runbook validates Module 02 end-to-end using existing APIs only.
Auth uses **Authorization: Bearer <RAW_API_KEY>** only.

---

## Preflight

- Confirm `API_BASE_URL` (example: `http://localhost:5000`).
- Confirm a valid API key with access to at least one client and matter.
- If testing from a browser, confirm CORS allows your origin.

---

## QA Steps (Manual)

### 1) List clients
**Request**: `GET /api/clients`

**Expected**
- HTTP 200
- JSON shape: `{ data: [...], meta: { limit: 200 } }`
- Each row includes `id`, `org_id`, `name`, `created_at`

---

### 2) Pick a client_id
- Choose the first `data[0].id` from the response.
- If `data` is empty, stop and report “No clients found”.

---

### 3) List matters for client
**Request**: `GET /api/matters?client_id=<client_id>`

**Expected**
- HTTP 200
- JSON shape: `{ data: [...], meta: { limit: 200 } }`
- Each row includes `id`, `client_id`, `title`, `status`, `created_at`
- `client_id` matches the requested ID

---

### 4) Pick a matter_id
- Choose the first `data[0].id` from the response.
- If `data` is empty, stop and report “No matters found for client”.

---

### 5) List notices for matter
**Request**: `GET /api/notices?matter_id=<matter_id>`

**Expected**
- HTTP 200
- JSON shape: `{ data: [...], meta: { limit: 200 } }`
- Each row includes `id`, `matter_id`, `provider_id`, `status`, `created_at`
- `matter_id` matches the requested ID

---

### 6) Missing param validation (400)

**Request**: `GET /api/matters` (no `client_id`)

**Expected**
- HTTP 400
- JSON: `{ "error": "client_id is required", "field": "client_id" }`

**Request**: `GET /api/notices` (no `matter_id`)

**Expected**
- HTTP 400
- JSON: `{ "error": "matter_id is required", "field": "matter_id" }`

---

### 7) Optional auth validation (401)

**Request**: `GET /api/clients` with an invalid API key

**Expected**
- HTTP 401
- Response body may be HTML (Flask default)

---

## Exit Criteria

- All required steps above match expected outcomes.
- If any step fails, record the HTTP status and response body.

